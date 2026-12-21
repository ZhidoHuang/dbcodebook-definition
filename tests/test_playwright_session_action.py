"""Exercise the native CLI adapter against generated download and website actions."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import argparse
import base64
import shutil
import hashlib
import copy
import zipfile
import re

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from playwright_session_action import (
    build_code, bind_code, Session, run_sync, observe_sync, confirm_saved_sync, saved_note_sections,
    run_website_prepare, record_sync_resolution,
)
from unittest.mock import patch
from recover_dbcodebook_export import build_download_browser_action


def exercise_session_budget(root):
    """A blank CLI response may be recovered, but cannot reset its time budget."""
    session = Session('fixture', root, root / 'budget.js', tab_id='target')
    clock = {'time': 100}
    timeouts = []
    responses = [(30, ''), (3, '{"ok":true}'), (2, '{"ok":true}')]

    def run(*args, **kwargs):
        timeouts.append(kwargs['timeout'])
        elapsed, output = responses.pop(0)
        clock['time'] += elapsed
        return argparse.Namespace(returncode=0, stdout=output, stderr='')

    with patch('playwright_session_action.time.monotonic', lambda: clock['time']), patch(
            'playwright_session_action.subprocess.run', side_effect=run):
        assert session.code('async page => ({ok:true})') == {'ok': True}
        assert timeouts == [40, 10], timeouts
        assert session.cli_call_timings_ms == [30000, 3000]
        assert session.deadline is None
        assert session.code('async page => ({ok:true})')['ok']
        assert timeouts == [40, 10, 40], 'A later independent operation gets its own budget'
        session.deadline = clock['time'] + 5
        responses[:] = [(5, '')]
        try:
            session.code('async page => ({ok:true})')
            raise AssertionError('Recovery restarted an exhausted operation')
        except TimeoutError:
            pass
        assert timeouts == [40, 10, 40, 5], 'No second subprocess after exhaustion'
        assert session.deadline == clock['time'], 'Restore the caller deadline after failure'
        assert session.cli_call_timings_ms == [5000]


def exercise_current_target_first(root):
    """A verified current target must not probe an unrelated unresponsive page."""
    bound = bind_code("async page => ({name:page.name})", "expected-target")
    unknown = bind_code("async page => ({name:page.name})", "unknown-target")
    script = root / "current-target-first.cjs"
    script.write_text(r"""
const assert = require('node:assert/strict');
const targetKey = Symbol.for('dbCodeBook.targetId');
const other = {name:'other',isClosed:()=>false,on:()=>{},off:()=>{}};
const target = {name:'target',isClosed:()=>false,on:()=>{},off:()=>{}};
let probes = [];
const context = {pages:()=>[other,target],newCDPSession:async page=>{
  probes.push(page.name);
  if(page===other) throw Error('unresponsive unrelated page');
  return {send:async()=>({targetInfo:{targetId:'expected-target'}}),detach:async()=>{}};
}};
other.context=target.context=()=>context;
(async()=>{
  assert.deepEqual(await (BOUND)(target),{name:'target'});
  assert.deepEqual(probes,['target']);
  other[targetKey]='other-target';
  assert.deepEqual(await (BOUND)(other),{name:'target'},'Current page must not replace bound identity');
  await assert.rejects(()=>(UNKNOWN)(other),/Bound tab is closed or unavailable/);
})().catch(error=>{console.error(error);process.exitCode=1;});
""".replace("BOUND", bound).replace("UNKNOWN", unknown), encoding="utf-8")
    subprocess.run(["node", str(script)], check=True)


def exercise_prepare_reentry(root):
    scope = {'kind': 'website-prepare', 'action_sha256': 'fixture'}
    code = "async page => {page.calls++; await page.ready; return {ok:true,status:'WEBSITE_EDITOR_READY'};}"
    first = bind_code(code, 'target', 'first', retain_receipt=True, receipt_scope=scope)
    other = bind_code(code, 'target', 'other', retain_receipt=True, receipt_scope=scope)
    failing = bind_code("async page => {page.calls++; throw Error('ended failure');}",
                        'target', 'failed', retain_receipt=True, receipt_scope=scope)
    script = root / 'prepare-reentry.cjs'
    source = r"""
const assert = require('node:assert/strict');
const key = Symbol.for('dbCodeBook.targetId');
let release;
const context = {pages:()=>[page]};
const page = {context:()=>context,isClosed:()=>false,on:()=>{},off:()=>{},calls:0,
  [key]:'target',ready:new Promise(resolve=>{release=resolve;})};
(async()=>{
  const a=(__FIRST__)(page), b=(__FIRST__)(page);
  assert.equal(page.calls,1,'pending reentry must not rerun');
  await assert.rejects(()=>(__OTHER__)(page),/BOUND_ACTION_PENDING/);
  release(); const [x,y]=await Promise.all([a,b]);
  assert.deepEqual(x,y);assert.equal(x.tab_id,'target');
  assert.deepEqual(await (__FIRST__)(page),x);assert.equal(page.calls,1,'completed reentry must not rerun');
  const receipts=context[Symbol.for('dbCodeBook.syncReceipts')];
  receipts.set('uncertain-submit',{id:'uncertain-submit',tab_id:'target',state:'failed',scope:{step:'submit'}});
  await assert.rejects(()=>(__OTHER__)(page),/BOUND_ACTION_PENDING/);
  receipts.delete('uncertain-submit');
  const failed=await (__FAILED__)(page);
  assert.equal(failed.status,'WEBSITE_PREPARE_INCOMPLETE');assert.match(failed.error,/ended failure/);
  assert.equal((await (__OTHER__)(page)).ok,true,'ended failure permits a new attempt');
  assert.equal(page.calls,3);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
    script.write_text(source.replace('__FIRST__', first).replace('__OTHER__', other)
                      .replace('__FAILED__', failing), encoding='utf-8')
    subprocess.run(['node', str(script)], check=True)


def exercise_prepare_closed_target(root):
    scope = {'kind': 'website-prepare', 'action_sha256': 'fixture'}
    body = "async page => ({ok:true,url:page.url()})"
    def bound(target, receipt):
        return bind_code(body, target, receipt, expires_at_ms=4102444800000,
                         retain_receipt=True, receipt_scope=scope,
                         recovery_url='http://localhost/nodes/post/132/')
    generated = {}
    class Capture:
        def code(self, code):
            generated['code'] = code
            return {'recorded':True}
    for status, receipt in [('ARTICLE_PAGE_RETURNED','submit'),
                            ('ARTICLE_SAVED_CONFIRMED','submit2')]:
        result = {'status':status}
        record_sync_resolution(Capture(), {'observation':{'receipt_id':receipt,
            'tab_id':'new-target','scope':{'step':'submit'}}}, result)
        assert result['receipt_resolution_recorded'] is True
        generated[receipt] = generated['code']
    script = root / 'prepare-closed-target.cjs'
    source = r"""
const assert=require('node:assert/strict');
const key=Symbol.for('dbCodeBook.targetId');let created=0,gotos=0;
const old={name:'old',closed:false,isClosed(){return this.closed},on:()=>{},off:()=>{},
  url:()=> 'http://localhost/nodes/post/132/',[key]:'target'};
const other={name:'other',isClosed:()=>false,on:()=>{},off:()=>{},[key]:'other'};
let pages=[old,other];
const context={pages:()=>pages,newPage:async()=>{
  created++;let address='about:blank';
  const p={name:'replacement',isClosed:()=>false,on:()=>{},off:()=>{},context:()=>context,
    url:()=>address,setUrl:url=>{address=url;},goto:async (url,options)=>{
      gotos++;address=url;assert.equal(options.waitUntil,'commit');
      throw Error('page.goto: Timeout exceeded');
    }};
  pages.push(p);return p;
},newCDPSession:async page=>({send:async()=>({targetInfo:{targetId:page.name==='replacement'?'new-target':page.name}}),detach:async()=>{}})};
old.context=other.context=()=>context;
(async()=>{
 const initial=await (__INITIAL__)(old);assert.equal(initial.tab_id,'target');assert.equal(initial.binding_recovered,false);
 old.closed=true;pages=[other];
 const result=await (__RECOVERY__)(other);
 assert.equal(created,1);assert.equal(result.tab_id,'new-target');assert.equal(result.binding_recovered,true);
 assert.equal(result.url,'http://localhost/nodes/post/132/');
 const page=pages.find(p=>p.name==='replacement');page.setUrl('http://localhost/nodes/edit/335/');
 page.unsaved='unsaved editor content';
 const receipts=context[Symbol.for('dbCodeBook.syncReceipts')];
 const submit={id:'submit',tab_id:'new-target',state:'running',scope:{step:'submit'},
   submission_requested:true,result:{status:'SUBMISSION_UNCERTAIN'}};
 receipts.set('submit',submit);
 await assert.rejects(()=>(__AGAIN__)(other),/BOUND_ACTION_PENDING/);
 assert.deepEqual(await (__ACK__)(page),{recorded:false});
 assert.equal(submit.resolution,undefined);
 submit.state='failed';
 await assert.rejects(()=>(__AGAIN__)(other),/BOUND_ACTION_PENDING/);
 const originalResult=submit.result, originalState=submit.state;
 assert.deepEqual(await (__ACK__)(page),{recorded:true});
 assert.equal(submit.result,originalResult);assert.equal(submit.state,originalState);
 assert.equal(submit.resolution.status,'ARTICLE_PAGE_RETURNED');
 const again=await (__AGAIN__)(other);assert.equal(created,1);assert.equal(again.tab_id,'new-target');
 assert.equal(again.url,'http://localhost/nodes/edit/335/');assert.equal(gotos,1);
 assert.equal(page.unsaved,'unsaved editor content');
 const submit2={id:'submit2',tab_id:'new-target',state:'completed',scope:{step:'submit'},
   submission_requested:true,result:{status:'SUBMISSION_UNCERTAIN'}};
 receipts.set('submit2',submit2);
 await assert.rejects(()=>(__AFTER__)(other),/BOUND_ACTION_PENDING/);
 const saved=submit2.result;
 assert.deepEqual(await (__ACK2__)(page),{recorded:true});
 assert.equal(submit2.result,saved);assert.equal(submit2.state,'completed');
 assert.equal(submit2.resolution.status,'ARTICLE_SAVED_CONFIRMED');
 assert.equal((await (__AFTER__)(other)).url,'http://localhost/nodes/edit/335/');
 receipts.set('not-submitted',{id:'not-submitted',tab_id:'new-target',state:'failed',
   scope:{step:'submit'},submission_requested:false});
 assert.equal((await (__NOT_SUBMITTED__)(other)).ok,true);
 await assert.rejects(()=>(__UNKNOWN__)(other),/Bound tab is closed or unavailable/);
 assert.equal(created,1,'unknown tab cannot create a replacement');
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
    script.write_text(source.replace('__INITIAL__', bound('target','initial'))
                      .replace('__RECOVERY__', bound('target','recovery'))
                      .replace('__AGAIN__', bound('target','again'))
                      .replace('__AFTER__', bound('target','after'))
                      .replace('__NOT_SUBMITTED__', bound('target','not-submitted-prepare'))
                      .replace('__ACK__', generated['submit'])
                      .replace('__ACK2__', generated['submit2'])
                      .replace('__UNKNOWN__', bound('unknown','unknown')), encoding='utf-8')
    subprocess.run(['node', str(script)], check=True)


def exercise_prepare_python_receipt(root):
    output = root / 'prepare-result.json'
    action = {'base_url':'http://localhost:8000', 'post_id':'132',
              'identity_title_parts':['CHARLS','ADL']}
    class FakeSession:
        tab_id = 'target'
        code_path = root / 'prepare-result.browser.js'
        calls = []
        def code(self, code, *, receipt_id, expires_at_ms, recovery_url):
            assert self.operation_timeout == 245, 'binding, navigation and editor loading have separate bounded budgets'
            self.calls.append((receipt_id, expires_at_ms, recovery_url))
            self.code_path.with_suffix('.receipt.json').write_text(json.dumps({
                'receipt_id':receipt_id, 'tab_id':self.tab_id, 'scope':self.receipt_scope,
                'expires_at_ms':expires_at_ms}), encoding='utf-8')
            if len(self.calls)==1:
                raise subprocess.TimeoutExpired('fixture', 40)
            return {'ok':False, 'status':'WEBSITE_PREPARE_INCOMPLETE', 'error':'ended failure'}
    session = FakeSession()
    pending = run_website_prepare(session, action, output)
    assert pending['status']=='WEBSITE_PREPARE_PENDING' and not pending['operation_completed']
    output.write_text(json.dumps(pending), encoding='utf-8')
    receipt_path = session.code_path.with_suffix('.receipt.json')
    receipt_before, output_before = receipt_path.read_bytes(), output.read_bytes()
    changed = {**action, 'post_id':'133'}
    blocked = run_website_prepare(session, changed, output)
    assert blocked['status']=='WEBSITE_PREPARE_PENDING' and len(session.calls)==1
    assert receipt_path.read_bytes()==receipt_before and output.read_bytes()==output_before
    session.tab_id = 'different-target'
    assert run_website_prepare(session, action, output)['status']=='WEBSITE_PREPARE_PENDING'
    assert len(session.calls)==1 and receipt_path.read_bytes()==receipt_before
    session.tab_id = 'target'
    resumed = run_website_prepare(session, action, output)
    assert resumed['operation_completed'] and resumed['status']=='WEBSITE_PREPARE_INCOMPLETE'
    assert session.calls[0]==session.calls[1], 'same output and action must reuse identity and deadline'
    output.write_text(json.dumps(resumed), encoding='utf-8')
    later = run_website_prepare(session, action, output)
    assert later['operation_completed'] and session.calls[2][0]!=session.calls[0][0]
    assert session.calls[0][2]=='http://localhost:8000/nodes/post/132/'

    # Execute the actual generated page helper after binding used almost all
    # its dispatch allowance. The editor still gets its own preparation budget.
    class SlowBindingSession(FakeSession):
        def code(self, code, *, receipt_id, expires_at_ms, recovery_url):
            assert self.operation_timeout == 245
            script = root / 'prepare-after-slow-binding.cjs'
            script.write_text("const assert=require('node:assert/strict');\n"
                + "const {fake}=require(" + json.dumps(str(Path(__file__).with_name('website_prepare_cases.js'))) + ");\n"
                + "const {page,s}=fake({clock:" + str(expires_at_ms-300) + ",readyDelay:6000});\n"
                + "Date.now=()=>s.clock;\n(async()=>{const result=await (" + code + ")(page);"
                + "assert.equal(result.status,'WEBSITE_EDITOR_READY',JSON.stringify(result));"
                + "assert.equal(result.preparation_elapsed_ms,6000);"
                + "assert.equal(s.identityReads,0);"
                + "})().catch(e=>{console.error(e);process.exitCode=1;});", encoding='utf-8')
            subprocess.run(['node', str(script)], check=True)
            return {'ok':True,'status':'WEBSITE_EDITOR_READY'}
    slow = SlowBindingSession()
    slow.code_path = root / 'slow-binding.browser.js'
    assert run_website_prepare(slow, action, root/'slow-binding-result.json')['ok']


def exercise_sync_receipts(root):
    """Keep the original browser promise observable across unrelated CLI calls."""
    receipt_id = "a" * 32
    scope = {"sync_run_id": "fixture-run", "sync_attempt": 1, "step": "body_import"}
    original = bind_code("""async page => {
      page.imports++;
      await page.importReady;
      dbCodeBookOperationReceipt.verified = {body:true};
      return {ok:true,status:'BODY_IMPORTED'};
    }""", "fixture-target", receipt_id, retain_receipt=True, receipt_scope=scope)
    unrelated = bind_code("async page => ({ok:true,status:'READ_ONLY'})", "fixture-target", "b" * 32)
    rejected = bind_code("async page => {throw Error('fixture import failed');}",
                         "fixture-target", "c" * 32, retain_receipt=True, receipt_scope=scope)
    expired = bind_code("async page => {page.imports++;}", "fixture-target", "d" * 32,
                       expires_at_ms=1, retain_receipt=True, receipt_scope=scope)
    script = root / "sync-receipts.cjs"
    script.write_text(r"""
const assert = require('node:assert/strict');
const receiptsKey = Symbol.for('dbCodeBook.syncReceipts');
let release;
const context = {pages: () => [page]};
const page = {context:() => context, isClosed:() => false, imports:0,
  importReady:new Promise(resolve => {release=resolve;}),
  on:() => {}, off:() => {}, [Symbol.for('dbCodeBook.targetId')]:'fixture-target'};
(async () => {
  const running = (ORIGINAL)(page);
  const receipts = context[receiptsKey];
  assert.ok(receipts instanceof Map);
  const receipt = receipts.get(RECEIPT);
  assert.equal(receipt.state, 'running');
  assert.equal(receipt.submission_requested, null, 'Legacy helpers have no submit tracking evidence');
  assert.equal(receipt.tab_id, 'fixture-target');
  assert.deepEqual(receipt.scope, SCOPE);
  const operation = receipt.operation;
  assert.ok(operation instanceof Promise);
  assert.equal(page.imports, 1);
  assert.equal((await (UNRELATED)(page)).status, 'READ_ONLY');
  assert.equal(context[receiptsKey], receipts);
  assert.equal(receipts.size, 1, 'Generic code must not add or replace stable receipts');
  assert.equal(receipts.get(RECEIPT), receipt);
  assert.equal(receipt.operation, operation);
  assert.equal(receipt.state, 'running');
  release();
  const result = await running;
  assert.equal(receipt.state, 'completed');
  assert.equal(receipt.result, result);
  assert.deepEqual(receipt.verified, {body:true});
  assert.equal(await receipt.operation, result);
  assert.equal(page.imports, 1, 'Observing the original operation must not replay import');
  await assert.rejects(() => (REJECTED)(page), /fixture import failed/);
  const failed = receipts.get('c'.repeat(32));
  assert.equal(failed.state, 'failed');
  assert.match(failed.error, /fixture import failed/);
  assert.ok(failed.finished_at);
  assert.equal(receipts.get(RECEIPT), receipt, 'Later sync phases retain prior receipts');
  await assert.rejects(() => (EXPIRED)(page), /expired before execution/);
  assert.equal(receipts.size, 2);
  assert.equal(page.imports, 1);
})().catch(error => {console.error(error);process.exitCode=1;});
""".replace("ORIGINAL", original).replace("UNRELATED", unrelated)
       .replace("(REJECTED)", "(" + rejected + ")").replace("EXPIRED", expired)
       .replace("RECEIPT", json.dumps(receipt_id)).replace("SCOPE", json.dumps(scope)), encoding="utf-8")
    subprocess.run(["node", str(script)], check=True)


def exercise_sync_observation(root, action, failed_result):
    action = copy.deepcopy(action)
    action['payload'].update(edit_url='http://localhost/nodes/edit/', create=True)
    scripts = []
    class Observer:
        tab_id = "fixture-target"
        observed = {"state": "running", "submission_requested": False}
        def code(self, code):
            scripts.append(code)
            return copy.deepcopy(self.observed)
        def upload(self, *args):
            raise AssertionError('Observation must not upload')
        def discard(self, *args):
            raise AssertionError('Observation must not discard')
        def select_target(self, *args):
            raise AssertionError('Observation must keep the original tab')
        def call(self, *args):
            raise AssertionError('Observation must not reload or dispatch another action')
    observer = Observer()
    original_failure = copy.deepcopy(failed_result)
    pending = observe_sync(observer, action, failed_result)
    again = observe_sync(observer, action, failed_result)
    assert pending['status'] == again['status'] == 'SYNC_ACTION_PENDING'
    assert pending['read_only'] and pending['next_action'] == 'observe_same_receipt_later'
    assert failed_result == original_failure
    assert scripts[0] == scripts[1], 'A second observation must read the same receipt'
    known_rejection = {**failed_result, 'status':'SYNC_SAVE_REJECTED', 'error':'database is locked'}
    before_calls = len(scripts)
    rejected = observe_sync(observer, action, known_rejection)
    record_sync_resolution(observer, known_rejection, rejected)
    assert rejected['status'] == 'SYNC_SAVE_REJECTED' and rejected['result_source'] == 'original_save_response'
    assert len(scripts) == before_calls, 'A known rejection must not poll the browser again'
    original_result = {"ok": True, "status": "ARTICLE_PAGE_RETURNED",
                       **{key: action['payload'][key] for key in
                          ('sync_run_id', 'sync_attempt', 'sync_started_at')}}
    observer.observed = {'state': 'completed', 'result': original_result, 'submission_requested': True}
    recovered = observe_sync(observer, action, failed_result)
    assert recovered['ok'] and recovered['status'] == 'ARTICLE_PAGE_RETURNED'
    assert recovered['recovered_original_result'] and recovered['recovery']['read_only']
    assert recovered['sync_run_id'] == original_result['sync_run_id']
    observer.observed = {'state': 'failed', 'error': 'import failed', 'submission_requested': False}
    ended = observe_sync(observer, action, failed_result)
    assert ended['status'] == 'SYNC_NOT_SUBMITTED'
    assert ended['operation_error'] == 'import failed'
    observer.observed['submission_requested'] = True
    uncertain = observe_sync(observer, action, failed_result)
    assert uncertain['status'] == 'SYNC_SAVE_CHECK_REQUIRED'
    assert uncertain['next_action'] == 'read_only_saved_state_check'
    # Late return uses the same original receipt and normal completion checks.
    late_action=copy.deepcopy(action)
    late_action['payload'].update(create=True,edit_url='http://localhost/nodes/edit/',desired_title='Late fixture',attachments=[{'name':'fixture.xlsx'}],preload_sha256='c'*64)
    late_failed=copy.deepcopy(failed_result)
    late_failed['observation']['scope']['preload_sha256']='c'*64
    late_failed.setdefault('browser_elapsed_ms',123)
    observer.observed.update(verified={k:True for k in ('edit_url_verified','title_verified','body_verified','attachment_order_verified')},
        url='http://localhost/nodes/post/local-123/',returned_post={'id':123,'title':late_action['payload']['desired_title'],
        'documents':[x['name'] for x in late_action['payload']['attachments']]})
    with patch('playwright_session_action.validate_sync_files') as check_files:
        late=observe_sync(observer,late_action,late_failed)
        assert late['ok'] and late['late_navigation_observed'] and late['status']=='ARTICLE_PAGE_RETURNED'
        assert late['original_operation_state']=='failed' and not late['recovered_original_result']
        check_files.assert_called_once_with(late_action['payload'])
    # The public URL can use a remote ID while post-data uses the local edit ID.
    response_action=copy.deepcopy(late_action)
    response_action['payload'].update(create=False,edit_url='http://localhost/nodes/edit/377/',post_url='http://localhost/nodes/post/123/')
    observer.observed.update(state='completed',returned_post={**observer.observed['returned_post'],'id':377},
        result={**original_result,'ok':False,'status':'SUBMISSION_UNCERTAIN',
                'save_response':{'http_status':200,'status':None}})
    with patch('playwright_session_action.validate_sync_files'):
        assert observe_sync(observer,response_action,late_failed)['status']=='ARTICLE_PAGE_RETURNED'
        observer.observed['result']['save_response']['http_status']=400
        assert observe_sync(observer,response_action,late_failed)['status']=='SYNC_SAVE_CHECK_REQUIRED'
        observer.observed['result']['save_response']['http_status']=200
        observer.observed['returned_post']['id']=999
        assert observe_sync(observer,response_action,late_failed)['status']=='SYNC_SAVE_CHECK_REQUIRED'
    observer.observed.update(state='failed',returned_post={**observer.observed['returned_post'],'id':123})
    observer.observed['url']=None
    assert observe_sync(observer,late_action,late_failed)['status']=='SYNC_SAVE_CHECK_REQUIRED'
    observer.observed['url']='http://localhost/nodes/post/local-123/'
    observer.observed['returned_post']['title']='Another topic'
    assert observe_sync(observer,late_action,late_failed)['status']=='SYNC_SAVE_CHECK_REQUIRED'
    observer.observed.pop('verified');observer.observed.pop('url');observer.observed.pop('returned_post')

    # Old prepared helpers did not record the click boundary. A terminated
    # submit operation is still uncertain when that tracking field is absent.
    for legacy_receipt in ({'state':'failed'}, {'state':'failed', 'submission_requested':None}):
        observer.observed = legacy_receipt
        legacy_submit = observe_sync(observer, action, failed_result)
        assert legacy_submit['status'] == 'SYNC_SAVE_CHECK_REQUIRED'
        assert legacy_submit['next_action'] == 'read_only_saved_state_check'
        earlier_step = copy.deepcopy(failed_result)
        earlier_step['observation']['step'] = 'body_import'
        earlier_step['observation']['scope']['step'] = 'body_import'
        legacy_import = observe_sync(observer, action, earlier_step)
        assert legacy_import['status'] == 'SYNC_NOT_SUBMITTED'
    observer.observed = {'state': 'unavailable'}
    unavailable = observe_sync(observer, action, failed_result)
    assert unavailable['status'] == 'SYNC_RECEIPT_UNAVAILABLE' and unavailable['read_only']
    assert unavailable['next_action'] == 'read_only_saved_state_check'
    missing_receipt = copy.deepcopy(failed_result)
    missing_receipt['observation']['receipt_id'] = None
    before = len(scripts)
    unavailable = observe_sync(observer, action, missing_receipt)
    assert unavailable['status'] == 'SYNC_RECEIPT_UNAVAILABLE'
    assert len(scripts) == before, 'A missing receipt cannot dispatch or infer another action'
    # A valid failure receipt may not be used with a different action or tab.
    for key in ('sync_run_id', 'sync_attempt', 'sync_started_at'):
        changed = copy.deepcopy(failed_result)
        changed[key] = 'another synchronization'
        try:
            observe_sync(observer, action, changed)
            raise AssertionError('Mismatched synchronization identity accepted')
        except ValueError:
            pass
    for key, value in (('tab_id', 'another-target'), ('scope', {'sync_run_id': 'another-run'})):
        changed = copy.deepcopy(failed_result)
        changed['observation'][key] = value
        try:
            observe_sync(observer, action, changed)
            raise AssertionError('Mismatched observation identity accepted')
        except ValueError:
            pass
    observer.observed = {'state': 'completed', 'result': {**original_result, 'sync_attempt': 999}}
    try:
        observe_sync(observer, action, failed_result)
        raise AssertionError('Mismatched original success result accepted')
    except ValueError:
        pass

    # Execute the actual observer JavaScript with a never-finished import. Only
    # its ten-second observation timer is accelerated; the operation stays pending.
    script = root / "sync-observation.cjs"
    script.write_text(r"""
const assert = require('node:assert/strict');
const timers = [];
const realTimer = globalThis.setTimeout;
globalThis.setTimeout = (fn, ms) => {timers.push(ms);return realTimer(fn, ms<=10000 ? 1 : ms);};
let fakeNow=0; Date.now=()=>fakeNow;
const receipts = new Map();
const context = {[Symbol.for('dbCodeBook.syncReceipts')]:receipts};
const forbidden = () => {throw Error('Observation attempted a browser mutation');};
const page = {context:() => context, goto:forbidden, reload:forbidden, locator:forbidden};
const operation = new Promise(() => {});
const receipt = {tab_id:'fixture-target',scope:SCOPE,state:'running',operation};
receipts.set(RECEIPT, receipt);
receipts.set('unrelated', {state:'completed',result:{ok:true,status:'ARTICLE_PAGE_RETURNED'}});
const observe = OBSERVER;
(async () => {
  assert.equal((await observe(page)).state, 'running');
  assert.equal((await observe(page)).state, 'running');
  assert.deepEqual(timers, [10000,10000]);
  assert.equal(receipts.get(RECEIPT), receipt);
  assert.equal(receipt.operation, operation);
  receipt.state='completed'; receipt.result={ok:true,status:'ARTICLE_PAGE_RETURNED'};
  const originalScopeKeys = Object.keys(receipt.scope);
  receipt.scope=Object.fromEntries(Object.entries(receipt.scope).reverse());
  assert.notDeepEqual(Object.keys(receipt.scope),originalScopeKeys);
  const completed = await observe(page);
  assert.equal(completed.result, receipt.result);
  assert.equal(timers.length, 2, 'A completed original operation returns immediately');
  receipt.state='failed';receipt.error='late import failed';
  assert.equal((await observe(page)).error, 'late import failed');
  receipt.submission_requested=true;
  page.url=()=> 'http://localhost/nodes/post/local-123/';
  page.locator=selector=>{assert.equal(selector,'#post-data');return {waitFor:async()=>{},count:async()=>1,evaluate:async read=>read({textContent:JSON.stringify({id:123,title:'Late fixture',documents:[{name:'fixture.xlsx'}]})})};};
  const late=await observe(page);assert.equal(late.returned_post.id,123);assert.equal(late.url,page.url());
  assert.deepEqual(late.returned_post.documents,['fixture.xlsx']);
  receipt.tab_id='another-target';
  await assert.rejects(() => observe(page), /receipt identity does not match/);
  receipts.delete(RECEIPT);
  assert.deepEqual(await observe(page), {state:'unavailable'});
})().catch(error => {console.error(error);process.exitCode=1;});
""".replace("OBSERVER", scripts[0])
       .replace("RECEIPT", json.dumps(failed_result['observation']['receipt_id']))
       .replace("SCOPE", json.dumps(failed_result['observation']['scope'])), encoding="utf-8")
    subprocess.run(["node", str(script)], check=True)

    # Exercise the generated observer itself against the observed failure mode:
    # the original submit receipt failed, with no response, and its navigation
    # arrives 35 s later. The fake clock avoids real waiting and forbids writes.
    class LateNavigationObserver:
        tab_id = 'fixture-target'
        def code(self, code):
            js = root / 'late-observation.cjs'
            source = r"""
const assert=require('node:assert/strict');
let clock=0, address='http://localhost/nodes/edit/', waits=0, reads=0;
Date.now=()=>clock;
const forbidden=()=>{throw Error('Observation attempted a browser mutation');};
const receipt={tab_id:'fixture-target',scope:SCOPE,state:'failed',error:'waitForURL timeout',
  submission_requested:true,verified:{edit_url_verified:true,title_verified:true,
    body_verified:true,attachment_order_verified:true}};
const context={[Symbol.for('dbCodeBook.syncReceipts')]:new Map([[RECEIPT,receipt]])};
const page={context:()=>context,url:()=>address,goto:forbidden,reload:forbidden,
  waitForURL:async (predicate,options)=>{waits++;assert.equal(options.waitUntil,'commit');
    assert.ok(options.timeout>=35000);clock+=35000;address='http://localhost/nodes/post/local-123/';
    assert.ok(predicate(new URL(address)));},
  locator:selector=>{assert.equal(selector,'#post-data');return {
    waitFor:async options=>{assert.equal(options.state,'attached');},count:async()=>1,
    evaluate:async read=>{reads++;return read({textContent:JSON.stringify({id:123,title:'Late fixture',
      documents:[{name:'fixture.xlsx'}]})});}};}};
(async()=>{const result=await (OBSERVE)(page);assert.equal(waits,1);assert.equal(reads,1);
  assert.equal(clock,35000);assert.equal(receipt.state,'failed');assert.equal(receipt.result,undefined);
  process.stdout.write(JSON.stringify(result));})().catch(e=>{console.error(e);process.exitCode=1;});
"""
            js.write_text(source.replace('OBSERVE', code)
                .replace('RECEIPT',json.dumps(late_failed['observation']['receipt_id']))
                .replace('SCOPE',json.dumps(late_failed['observation']['scope'])), encoding='utf-8')
            completed = subprocess.run(['node', str(js)], check=True, capture_output=True, text=True)
            return json.loads(completed.stdout)
    with patch('playwright_session_action.validate_sync_files'):
        late = observe_sync(LateNavigationObserver(), late_action, late_failed, wait_ms=60000)
    assert late['ok'] and late['status'] == 'ARTICLE_PAGE_RETURNED'
    assert late['original_operation_state'] == 'failed' and late['late_navigation_observed']

    # Run the generated observer against a response which completed after its
    # original wait timed out. No navigation, upload, or resubmission is allowed.
    rejection_action = copy.deepcopy(response_action)
    rejection_action['payload']['edit_url'] = 'http://localhost/nodes/edit/377/'
    observer.observed = {'state': 'completed', 'result': {'status': 'SUBMISSION_UNCERTAIN'}}
    observe_sync(observer, rejection_action, late_failed, wait_ms=0)
    rejection_js = scripts[-1]
    rejection_fixture = root / 'late-save-rejection.cjs'
    rejection_fixture.write_text(r"""
const assert=require('node:assert/strict');
const forbidden=()=>{throw Error('Observer must not navigate, upload, or submit');};
const scope=SCOPE, receiptId=RECEIPT;
const start=Date.parse('2026-11-24T09:00:00.000Z');
const timeoutResult={ok:false,status:'SUBMISSION_UNCERTAIN',save_response:null,
  sync_run_id:scope.sync_run_id,sync_attempt:scope.sync_attempt,
  sync_started_at:scope.sync_started_at,preload_sha256:scope.preload_sha256};
let receipt, requests, responseReads;
const context={[Symbol.for('dbCodeBook.syncReceipts')]:new Map()};
const page={context:()=>context,requests:async()=>requests,url:forbidden,goto:forbidden,
  reload:forbidden,locator:forbidden,waitForURL:forbidden,upload:forbidden};
const observe=OBSERVER;
function reset(){
  responseReads=0;
  receipt={tab_id:'fixture-target',scope:{...scope},state:'completed',
    started_at:'2026-11-24T09:00:00.000Z',finished_at:'2026-11-24T09:00:30.000Z',
    submission_requested:true,result:{...timeoutResult},verified:{edit_url_verified:true,
      title_verified:true,body_verified:true,attachment_order_verified:true}};
  context[Symbol.for('dbCodeBook.syncReceipts')].set(receiptId,receipt);
}
function request(options={}){
  const req={url:()=>options.url??'http://localhost/nodes/api/posts/377/update/',
    method:()=>options.method??'PUT',timing:()=>({startTime:options.start??start+1000,
      responseStart:64000,responseEnd:options.end??64500}),
    response:async()=>{responseReads++;return response;}};
  const response={request:()=>options.wrongRequest?{}:req,
    url:()=>req.url(),status:()=>options.status??500,
    text:async()=>'{"status":"error","message":"database is locked"}',
    json:async()=>({status:'error',message:'database is locked'})};
  return req;
}
(async()=>{
  reset();requests=[request()];
  const result=await observe(page);
  assert.equal(result.result.status,'SYNC_SAVE_REJECTED');
  assert.equal(result.result.next_action,'retry_same_workflow');
  assert.equal(receipt.result.save_response.http_status,500);
  assert.deepEqual(receipt.result.original_timeout_result,timeoutResult);
  const savedResult=receipt.result, reads=responseReads;
  await observe(page);
  assert.equal(receipt.result,savedResult,'Repeated observation preserves rejection');
  assert.equal(responseReads,reads,'Repeated observation does not collect again');
  for(const options of [
    {start:start-1},{start:start+31000},{url:'https://foreign.example/nodes/api/posts/377/update/'},
    {url:'http://localhost/nodes/api/posts/123/update/'},{method:'POST'},
    {end:-1},{status:200},{wrongRequest:true}
  ]){
    reset();requests=[request(options)];await observe(page);
    assert.equal(receipt.result.status,'SUBMISSION_UNCERTAIN',JSON.stringify(options));
  }
  reset();requests=[request(),request()];await observe(page);
  assert.equal(receipt.result.status,'SUBMISSION_UNCERTAIN','Ambiguous requests stay pending');
  for(const field of ['edit_url_verified','title_verified','body_verified','attachment_order_verified']){
    reset();receipt.verified[field]=false;requests=[request()];await observe(page);
    assert.equal(receipt.result.status,'SUBMISSION_UNCERTAIN',field);
  }
  reset();receipt.submission_requested=false;requests=[request()];await observe(page);
  assert.equal(receipt.result.status,'SUBMISSION_UNCERTAIN');
  reset();receipt.scope.sync_attempt='another-attempt';requests=[request()];
  await assert.rejects(()=>observe(page),/receipt identity does not match/);
})().catch(error=>{console.error(error);process.exitCode=1;});
""".replace('OBSERVER', rejection_js)
       .replace('RECEIPT', json.dumps(late_failed['observation']['receipt_id']))
       .replace('SCOPE', json.dumps(late_failed['observation']['scope'])), encoding='utf-8')
    subprocess.run(['node', str(rejection_fixture)], check=True)


def exercise_late_success_response(root):
    """A late 2xx is evidence only; normal page/file checks still decide success."""
    payload = {'sync_run_id':'late-success-fixture','sync_attempt':1,
        'sync_started_at':'2026-11-24T09:00:00.000Z','preload_sha256':'c'*64,
        'edit_url':'http://localhost/nodes/edit/605/',
        'post_url':'http://localhost/nodes/post/245/','create':False,
        'desired_title':'Late fixture',
        'attachments':[{'name':'analysis_db.xlsx'},{'name':'analysis_codebook.xlsx'}]}
    scope = {**{k:payload[k] for k in ('sync_run_id','sync_attempt','sync_started_at','preload_sha256')},'step':'submit'}
    failed = {**{k:payload[k] for k in ('sync_run_id','sync_attempt','sync_started_at')},
        'status':'SUBMISSION_UNCERTAIN','browser_elapsed_ms':30000,
        'observation':{'receipt_id':'d'*32,'tab_id':'fixture-target','step':'submit','scope':scope}}
    generated = []
    class Capture:
        tab_id='fixture-target'
        def code(self, code):
            generated.append(code)
            return {'state':'running','submission_requested':True}
    action={'payload':payload}
    assert observe_sync(Capture(),action,failed,wait_ms=0)['status']=='SYNC_ACTION_PENDING'
    script=root/'late-success-response.cjs'
    script.write_text(r"""
const assert=require('node:assert/strict');
const scope=SCOPE, receiptId=RECEIPT;
const base=Date.parse('2026-11-24T09:00:00.000Z');
Date.now=()=>base+31000;
const observe=OBSERVER;
const forbidden=()=>{throw Error('Observer must not write, navigate, upload, or resubmit');};
const results=[];
async function run(name,options={},capture=true,success=false){
 const timeoutResult={ok:false,status:'SUBMISSION_UNCERTAIN',save_response:null,
   sync_run_id:scope.sync_run_id,sync_attempt:scope.sync_attempt,
   sync_started_at:scope.sync_started_at,preload_sha256:scope.preload_sha256};
 const receipt={tab_id:'fixture-target',scope:{...scope},state:'completed',
   started_at:options.startedAt??'2026-11-24T09:00:00.000Z',
   finished_at:options.finishedAt??'2026-11-24T09:00:30.000Z',
   submission_requested:options.submitted??true,result:{...timeoutResult},
   verified:{edit_url_verified:true,title_verified:true,body_verified:true,attachment_order_verified:true}};
 if(options.verifiedFalse)receipt.verified[options.verifiedFalse]=false;
 if(options.resultStatus)receipt.result.status=options.resultStatus;
 if(options.scopeMismatch)receipt.scope.sync_attempt=999;
 if(options.wrongTab)receipt.tab_id='another-tab';
 let responseReads=0;
 const req={url:()=>options.requestUrl??'http://localhost/nodes/api/posts/605/update/',
   method:()=>options.method??'PUT',timing:()=>({startTime:options.start??base+1000,
     responseStart:29846.763,responseEnd:options.responseEnd??30319.17}),
   response:async()=>{responseReads++;return options.noResponse?null:response;}};
 const response={request:()=>options.wrongRequest?{}:req,url:()=>req.url(),
   status:()=>options.httpStatus??200,json:async()=>{
     if(options.bodyUnreadable)throw Error('Response body is not available after navigation');
     return options.body??{status:'success'};}};
 const context={[Symbol.for('dbCodeBook.syncReceipts')]:new Map([[receiptId,receipt]])};
 const address=options.pageUrl??'http://localhost/nodes/post/245/';
 const docs=options.documents??['analysis_db.xlsx','analysis_codebook.xlsx'];
 const post={id:options.postId??605,title:options.title??'Late fixture',documents:docs.map(name=>({name}))};
 const page={context:()=>context,requests:async()=>options.ambiguous?[req,req]:[req],
   url:()=>address,goto:forbidden,reload:forbidden,upload:forbidden,waitForURL:forbidden,
   locator:selector=>{assert.equal(selector,'#post-data');return {
     waitFor:forbidden,count:async()=>options.missingPost?0:1,
     evaluate:async read=>read({textContent:JSON.stringify(post)})};}};
 if(options.scopeMismatch||options.wrongTab){
   await assert.rejects(()=>observe(page),/receipt identity does not match/);
   results.push({name,thrown:true});return;
 }
 const observed=await observe(page),save=receipt.result.save_response;
 assert.equal(Boolean(save),capture,name+': capture');
 assert.equal(receipt.state,'completed',name+': original state is preserved');
 if(capture){
   assert.equal(save.http_status,options.httpStatus??200,name);
   assert.equal(save.request_timing.responseEnd,30319.17,name);
   assert.equal(save.method,'PUT',name);
   assert.equal(save.url,'http://localhost/nodes/api/posts/605/update/',name);
   assert.equal(receipt.result.late_save_response_observed,true,name);
   if((options.httpStatus??200)<300){
     assert.equal(receipt.result.status,'SUBMISSION_UNCERTAIN',name+': 2xx alone never completes');
     assert.equal(receipt.result.ok,false,name);
   }else{
     assert.equal(receipt.result.status,'SYNC_SAVE_REJECTED',name);
     assert.deepEqual(receipt.result.original_timeout_result,timeoutResult,name);
   }
 }
 if(options.bodyUnreadable)assert.match(save.body_error,/not available/);
 if(options.repeat){
   const prior=receipt.result;await observe(page);
   assert.equal(receipt.result,prior,'Repeated observation preserves the captured result');
   assert.equal(responseReads,1,'Repeated observation must not recollect or resubmit');
 }
 results.push({name,observed,expect_success:success,expect_rejection:(options.httpStatus??200)>=400&&capture});
}
(async()=>{
 await run('late-200-unreadable-complete-page',{bodyUnreadable:true,repeat:true},true,true);
 await run('late-200-success-complete-page',{},true,true);
 await run('late-204-unreadable-complete-page',{httpStatus:204,bodyUnreadable:true},true,true);
 await run('http-200-business-error',{body:{status:'error',message:'not saved'}},true,false);
 for(const [name,options] of [
   ['2xx-without-post-data',{bodyUnreadable:true,missingPost:true}],
   ['wrong-post-id',{postId:999}],['wrong-title',{title:'Another topic'}],
   ['wrong-attachment-order',{documents:['analysis_codebook.xlsx','analysis_db.xlsx']}],
   ['wrong-attachment-name',{documents:['analysis_db.xlsx','different.xlsx']}],
   ['wrong-public-url',{pageUrl:'http://localhost/nodes/post/246/'}],
   ['foreign-public-origin',{pageUrl:'https://foreign.example/nodes/post/245/'}],
   ['still-editor',{pageUrl:'http://localhost/nodes/edit/605/'}]
 ])await run(name,options,true,false);
 for(const [name,options] of [
   ['request-before-original-window',{start:base-1}],
   ['request-after-original-window',{start:base+30001}],
   ['invalid-window',{startedAt:'not-a-date'}],
   ['reversed-window',{finishedAt:'2026-11-24T08:59:59.000Z'}],
   ['wrong-request-origin',{requestUrl:'https://foreign.example/nodes/api/posts/605/update/'}],
   ['wrong-request-post-id',{requestUrl:'http://localhost/nodes/api/posts/245/update/'}],
   ['nonexact-update-url',{requestUrl:'http://localhost/nodes/api/posts/605/update/?other=1'}],
   ['wrong-request-method',{method:'POST'}],['unfinished-request',{responseEnd:-1}],
   ['wrong-response-request',{wrongRequest:true}],['no-response',{noResponse:true}],
   ['ambiguous-original-requests',{ambiguous:true}],['not-submitted',{submitted:false}],
   ['not-uncertain-result',{resultStatus:'OTHER'}],['http-199',{httpStatus:199}],
   ['http-300',{httpStatus:300}],['http-399',{httpStatus:399}]
 ])await run(name,options,false,false);
 for(const key of ['edit_url_verified','title_verified','body_verified','attachment_order_verified'])
   await run('missing-prior-'+key,{verifiedFalse:key},false,false);
 await run('wrong-receipt-scope',{scopeMismatch:true},false,false);
 await run('wrong-receipt-tab',{wrongTab:true},false,false);
 await run('late-http-400-retains-rejection',{httpStatus:400,body:{status:'error',message:'bad request'}},true,false);
 await run('late-http-500-retains-rejection',{httpStatus:500,body:{status:'error',message:'database is locked'}},true,false);
 process.stdout.write(JSON.stringify(results));
})().catch(error=>{console.error(error);process.exitCode=1;});
""".replace('OBSERVER',generated[-1]).replace('RECEIPT',json.dumps(failed['observation']['receipt_id']))
       .replace('SCOPE',json.dumps(scope)),encoding='utf-8')
    node=subprocess.run(['node',str(script)],check=True,capture_output=True,encoding='utf-8')
    results=json.loads(node.stdout)
    class Observed:
        tab_id='fixture-target'
        def __init__(self,value):self.value=value
        def code(self,code):return copy.deepcopy(self.value)
    for case in results:
        if case.get('thrown'):continue
        with patch('playwright_session_action.validate_sync_files') as files:
            result=observe_sync(Observed(case['observed']),action,failed,wait_ms=0)
            if case['expect_success']:
                assert result['ok'] and result['status']=='ARTICLE_PAGE_RETURNED',case['name']
                assert result['late_navigation_observed'] and result['save_response']['http_status'] in (200,204)
                files.assert_called_once_with(payload)
            else:
                assert not result['ok'],case['name']
                expected='SYNC_SAVE_REJECTED' if case['expect_rejection'] else 'SYNC_NOT_SUBMITTED' if case['name']=='not-submitted' else 'SYNC_SAVE_CHECK_REQUIRED'
                assert result['status']==expected,case['name']
                files.assert_not_called()
    complete=next(c['observed'] for c in results if c['name']=='late-200-unreadable-complete-page')
    with patch('playwright_session_action.validate_sync_files',side_effect=ValueError('local file changed')):
        try:
            observe_sync(Observed(complete),action,failed,wait_ms=0)
            raise AssertionError('A changed local file bypassed the existing file validation')
        except ValueError as error:
            assert str(error)=='local file changed'
    (root/'late-success-cases.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('LATE_SUCCESS_RESPONSE_CASES_PASS',len(results),'plus existing-file-validation rejection')


def exercise_body_import(root):
    body = 'head' * 50 + '😀' + 'tail' * 45
    path = root / 'body-import.md'
    path.write_text(body, encoding='utf-8')
    scripts = []
    session = Session('fixture', root, root / 'body-import.js', tab_id='fixture-target')
    session.body_check = {'length_utf16':len(body.encode('utf-16-le')) // 2,
                          'head':body[:160], 'tail':body[-150:]}
    session.code = lambda code: scripts.append(code) or {'ok':True}
    session.upload('#content-import-input', path)
    assert len(scripts) == 1, 'Import and completion observation must share one original receipt'
    script = root / 'body-import.cjs'
    script.write_text(r"""
const assert = require('node:assert/strict');
const body = BODY;
let editor='Existing nonempty article', imported=false, waits=0;
global.document={querySelector:selector=>{assert.equal(selector,'#editor');return {value:editor};}};
const page={
  locator:selector=>{assert.equal(selector,'#content-import-input');return {
    setInputFiles:async()=>{setTimeout(()=>{editor=body;imported=true;},20);}
  };},
  waitForTimeout:()=>{throw Error('Body import must not use a fixed sleep');},
  waitForFunction:async(fn,expected,options)=>{
    waits++;
    assert.equal(options.timeout,30000);
    assert.equal(fn(expected),false,'Old nonempty content is not a completed import');
    assert.equal(expected.length_utf16,body.length,'Body checks use browser UTF-16 length');
    for(let i=0;i<100;i++) {
      if(fn(expected)) return;
      await new Promise(resolve=>setTimeout(resolve,2));
    }
    throw Error('Body import did not finish');
  }
};
(async()=>{
  assert.deepEqual(await (IMPORT)(page),{ok:true});
  assert.equal(imported,true);assert.equal(editor,body);assert.equal(waits,1);
})().catch(error=>{console.error(error);process.exitCode=1;});
""".replace('BODY',json.dumps(body)).replace('IMPORT',scripts[0]), encoding='utf-8')
    subprocess.run(['node',str(script)],check=True)


def exercise_saved_confirmation(root, source_action, failed_result):
    note = """# Fixture title

Fixture introduction.

<style>.custom-details { color: navy; }</style>

## 定义的组分概览

<details class="custom-details">
<summary>概览</summary>

| Group | Value |
| --- | --- |
| A | 1 |

</details>

## 定义的组分详情

<details class="custom-details">
<summary>详情</summary>

### Component A

Definition text.

<details><summary>Nested evidence</summary>Nested text.</details>

</details>

## References

Fixture reference.
"""
    action = copy.deepcopy(source_action)
    payload = action['payload']
    note_path = root / 'confirmation-note.md'
    note_path.write_text(note, encoding='utf-8')
    payload.update(note=str(note_path), note_sha256=hashlib.sha256(note_path.read_bytes()).hexdigest().upper(),
                   create=False, desired_title='Fixture title', post_url='http://localhost/nodes/post/123/',
                   edit_url='http://localhost/nodes/edit/123/', database_category='CHARLS')
    for item in payload['attachments']:
        item['name'] = Path(item['path']).name
    normalized, sections = saved_note_sections(note.strip())
    assert set(sections) == {'定义的组分概览', '定义的组分详情'}
    assert '<summary>概览</summary>' not in sections['定义的组分概览']
    assert '<details><summary>Nested evidence</summary>Nested text.</details>' in sections['定义的组分详情']
    assert normalized.count('__LAZY_SECTION__') == 2 and 'Fixture reference.' in normalized
    snapshot = {'url':payload['post_url'], 'id':123, 'category':'CHARLS', 'title':payload['desired_title'],
                'content':note.replace(sections['定义的组分概览'], 'Lazy overview placeholder.')
                              .replace(sections['定义的组分详情'], 'Lazy details placeholder.'),
                'documents':[{'name':item['name'], 'url':f'/media/uploads/123/doc_{index}.xlsx'}
                             for index,item in enumerate(payload['attachments'])],
                'sections':[{'url':'/nodes/api/posts/123/component-section/overview/', 'markdown':sections['定义的组分概览']},
                            {'url':'/nodes/api/posts/123/component-section/details/', 'markdown':sections['定义的组分详情']}]}
    verified = {key:True for key in ('edit_url_verified', 'title_verified', 'body_verified', 'attachment_order_verified')}
    out = root / 'saved-confirmation.json'
    original = root / 'original-sync-failure.json'
    original.write_text(json.dumps(failed_result), encoding='utf-8')
    original_bytes = original.read_bytes()
    class SavedSession:
        tab_id = 'fixture-target'
        operation_timeout = 40
        def __init__(self):
            self.scripts = []
            self.snapshot = copy.deepcopy(snapshot)
            self.current_url = snapshot['url']
            self.observed = {'state':'failed', 'submission_requested':True, 'verified':verified}
            self.corrupt_attachment = False
        def code(self, code):
            self.scripts.append(code)
            if code == 'async page => ({url: page.url()})':
                return {'url': self.current_url}
            if len(self.scripts) == 1:
                return self.observed
            assert self.operation_timeout == 120
            generated_payload = json.loads(re.search(r'const payload=(.*?);', code).group(1))
            for index, (item, target) in enumerate(zip(payload['attachments'], generated_payload['confirmation_downloads'], strict=True)):
                content = b'wrong remote bytes' if self.corrupt_attachment and index == 0 else Path(item['path']).read_bytes()
                Path(target['path']).write_bytes(content)
            return self.snapshot
        def upload(self, *args):
            raise AssertionError('Saved confirmation cannot upload or submit')
        def discard(self, *args):
            raise AssertionError('Saved confirmation cannot discard')
    saved_session = SavedSession()
    confirmed = confirm_saved_sync(saved_session, action, failed_result, original, out)
    assert confirmed['ok'] and confirmed['status'] == 'ARTICLE_SAVED_CONFIRMED'
    assert confirmed['read_only'] and confirmed['saved_content_verified']
    assert confirmed['saved_attachment_hashes_verified'] and len(confirmed['attachment_signatures']) == 2
    assert confirmed['original_result_path'] == str(original.resolve())
    assert original.read_bytes() == original_bytes, 'A confirmation must preserve original failure evidence'
    assert saved_session.operation_timeout == 40
    assert out.with_suffix('.saved-page.json').is_file()

    generated = root / 'saved-confirmation-browser.cjs'
    generated.write_text(r"""
const assert = require('node:assert/strict');
const saved = SNAPSHOT;
const library = null;
const confirm = GENERATED;
function fixture(failLazy, reuse=false, loaded=false, failNavigation=false) {
  const events=[];
  let current='about:blank', responseHandler, downloadHandler, closed=0, originalMutations=0, controlsReady=false;
  let articleOpened=false, downloadOpened=false;
  const originalMutation=()=>{originalMutations++;throw Error('Original bound page was modified');};
  const temporary={
    url:()=>current,
    bringToFront:async()=>{events.push('activate');},
    on:(name,fn)=>{assert.equal(name,'response');responseHandler=fn;events.push('listen');},
    off:(name,fn)=>{assert.equal(name,'response');assert.equal(fn,responseHandler);events.push('unlisten');responseHandler=null;},
    goto:async(url,options)=>{assert.ok(url===saved.url || (library && url===library.url));assert.equal(options.waitUntil,'commit');assert.equal(options.timeout,20000);current=url;events.push(url===saved.url?'goto':'goto-definitions');},
    locator:selector=>{
      if(selector==='details[data-component-details-url]:not([data-definition-library]):is([data-loaded="true"],[data-loading="true"],[open])')
        return {count:async()=>loaded ? 1 : 0};
      if(selector==='#post-data') return {textContent:async options=>{
        assert.equal(options.timeout,15000);events.push('post');
        return JSON.stringify(library && current===library.url ? library : {...saved,lazy_component_sections:library?['definitions','overview','details']:['overview','details']});
      }};
      assert.equal(controlsReady,true,'Wait for asynchronous article controls before reading them');
      assert.equal(selector,'details[data-component-details-url]:not([data-definition-library])');
      return {count:async()=>saved.sections.length,nth:index=>({
        evaluate:async fn=>fn({open:false,dataset:{lazyInitialized:'true',loaded:'false',loading:'false'}}),
        getAttribute:async name=>{assert.equal(name,'data-component-details-url');return saved.sections[index].url;},
        locator:summary=>{assert.equal(summary,':scope > summary');return {click:async options=>{
          assert.equal(options.noWaitAfter,true);assert.ok(responseHandler,'Listen before expanding lazy content');
          events.push('summary-'+index);
          const deliver=responseHandler;
          deliver({status:()=>200,request:()=>({method:()=>'GET'}),url:()=>new URL(saved.sections[index].url,saved.url).href,ok:()=>true,
            json:async()=>{if(failLazy)throw Error('fixture lazy read failed');return {status:'success',markdown:saved.sections[index].markdown};}});
        }};}
      })};
    },
    waitForFunction:async(fn,n,options)=>{assert.equal(n,2);assert.equal(options.timeout,15000);controlsReady=true;events.push('wait-controls');},
    waitForResponse:(predicate,options)=>{assert.equal(options.timeout,20000);events.push('wait-response');
      return new Promise(resolve=>{responseHandler=response=>{assert.ok(predicate(response));resolve(response);};});},
    getByRole:(role,options)=>{if(role==='link') {assert.equal(options.name,'查看全部定义');assert.equal(options.exact,true);return {getAttribute:async name=>{assert.equal(name,'href');return saved.definitions_url;}};}
      throw Error('Unexpected article control');},
    close:async options=>{assert.deepEqual(options,{runBeforeUnload:false});closed++;events.push('close');}
  };
  const downloadPage={
    waitForEvent:(name,options)=>{assert.equal(name,'download');assert.equal(options.timeout,30000);events.push('wait-download');
      return new Promise((resolve,reject)=>{
        downloadHandler=resolve;
        if(typeof failNavigation==='number') setImmediate(()=>reject(Error('Waited for download after HTTP response')));
      });},
    goto:async(url,options)=>{
      assert.equal(options.waitUntil,'commit');assert.equal(options.timeout,30000);assert.ok(downloadHandler);
      const file=new URL(url);
      assert.equal(file.origin,new URL(saved.url).origin);
      const index=saved.documents.findIndex(doc=>doc.url.startsWith('/media/')
        ? new URL(doc.url,saved.url).href===url
        : file.pathname==='/nodes/api/posts/'+saved.id+'/documents/download/' && file.searchParams.get('url')===doc.url);
      assert.ok(index>=0,'Use the saved internal post ID and the matching document reference');
      events.push('download-'+index);
      if(typeof failNavigation==='number') return {status:()=>failNavigation};
      if(failNavigation) throw Error('net::ERR_CONNECTION_REFUSED');
      const deliver=downloadHandler;downloadHandler=null;
      deliver({saveAs:async path=>{assert.equal(path,DOWNLOAD_PATHS[index]);events.push('save-'+index);},failure:async()=>null});
      throw Error('net::ERR_ABORTED');
    },
    close:async options=>{assert.deepEqual(options,{runBeforeUnload:false});events.push('close-download');}
  };
  const context={newPage:async()=>{
    if(!articleOpened) {articleOpened=true;events.push('new-page');return temporary;}
    if(!downloadOpened) {downloadOpened=true;events.push('new-download');return downloadPage;}
    events.push('new-page');return temporary;
  }};
  temporary.context=()=>context;
  const bound={url:()=> 'http://localhost/nodes/edit/123/',goto:originalMutation,close:originalMutation,
    locator:originalMutation,context:()=>context};
  if(reuse) Object.assign(bound,temporary,{url:()=>saved.url,goto:originalMutation,close:originalMutation});
  return {bound,events,closed:()=>closed,originalMutations:()=>originalMutations};
}
(async()=>{
  const downloads=['new-download','wait-download','download-0','save-0','wait-download','download-1','save-1','close-download'];
  const success=fixture(false);
  assert.deepEqual(await confirm(success.bound),saved);
  assert.deepEqual(success.events,['new-page','listen','activate','goto','post','wait-controls','summary-0','summary-1',
    ...downloads,'unlisten','close']);
  assert.equal(success.closed(),1);assert.equal(success.originalMutations(),0);
  const failure=fixture(true);
  await assert.rejects(()=>confirm(failure.bound),/fixture lazy read failed/);
  assert.deepEqual(failure.events,['new-page','listen','activate','goto','post','wait-controls','summary-0','unlisten','close']);
  assert.equal(failure.closed(),1);assert.equal(failure.originalMutations(),0);
  const reused=fixture(false,true);
  assert.deepEqual(await confirm(reused.bound),saved);
  assert.deepEqual(reused.events,['new-page','listen','activate','goto','post','wait-controls','summary-0','summary-1',...downloads,'unlisten','close']);
  assert.equal(reused.closed(),1);assert.equal(reused.originalMutations(),0);
  const reusedFailure=fixture(true,true);
  await assert.rejects(()=>confirm(reusedFailure.bound),/fixture lazy read failed/);
  assert.equal(reusedFailure.closed(),1);assert.equal(reusedFailure.originalMutations(),0);
  await assert.rejects(()=>confirm(fixture(false,true,false,true).bound),/ERR_CONNECTION_REFUSED/);
  const url=saved.documents[0].url;
  for(const invalid of ['https://foreign.example/file.xlsx','',null,'a'.repeat(63),'z'.repeat(64)]) {
    saved.documents[0].url=invalid;
    await assert.rejects(()=>confirm(fixture(false,true).bound),/Saved attachment link differs/);
  }
  saved.documents[0].url=url;
})().catch(error=>{console.error(error);process.exitCode=1;});
""".replace('GENERATED',saved_session.scripts[1]).replace('SNAPSHOT',json.dumps(snapshot,ensure_ascii=False))
       .replace('DOWNLOAD_PATHS',json.dumps([x['path'] for x in json.loads(re.search(r'const payload=(.*?);', saved_session.scripts[1]).group(1))['confirmation_downloads']])),encoding='utf-8')
    subprocess.run(['node',str(generated)],check=True)
    fixture_js = generated.read_text(encoding='utf-8')

    # Use the actual generated confirmation script to exercise the prepared
    # category: normalize case only; other database identities still fail.
    def check_category_variant(create):
        variant_action = copy.deepcopy(action)
        variant_action['payload'].update(
            create=create, database_category='share',
            identity_title_exact='Fixture title', identity_category='SHARE',
        )
        variant_session = SavedSession()
        confirm_saved_sync(variant_session, variant_action, failed_result, original, out)
        variant = fixture_js.replace(saved_session.scripts[1], variant_session.scripts[1])
        variant = variant.split('(async()=>{', 1)[0] + r"""
(async()=>{
  saved.category=EXPECTED;
  assert.deepEqual(await confirm(fixture(false,true).bound),saved);
  saved.category=OTHER_CASE;
  assert.deepEqual(await confirm(fixture(false,true).bound),saved);
  for (const invalidCategory of ['SHARE ', ' SHARE', 'SHARE-old', null, 1]) {
    saved.category=invalidCategory;
    await assert.rejects(()=>confirm(fixture(false,true).bound),/Saved database differs/);
  }
  saved.category='ELSA';
  await assert.rejects(()=>confirm(fixture(false,true).bound),/Saved database differs/);
})().catch(error=>{console.error(error);process.exitCode=1;});
""".replace('EXPECTED', json.dumps('share' if create else 'SHARE')) \
    .replace('OTHER_CASE', json.dumps('SHARE' if create else 'share'))
        generated.write_text(variant, encoding='utf-8')
        subprocess.run(['node',str(generated)],check=True)

    check_category_variant(False)
    check_category_variant(True)

    # The public article number may differ from its verified internal editor ID.
    mapped_action = copy.deepcopy(action)
    mapped_action['payload'].update(post_url='http://localhost/nodes/post/150/',
                                    edit_url='http://localhost/nodes/edit/353/')
    mapped_snapshot = copy.deepcopy(snapshot)
    mapped_snapshot.update(url=mapped_action['payload']['post_url'], id=353)
    for i, doc in enumerate(mapped_snapshot['documents']):
        doc['url'] = hashlib.sha256(f'document-{i}'.encode()).hexdigest()
    for section in mapped_snapshot['sections']:
        section['url'] = section['url'].replace('/posts/123/', '/posts/353/')
    mapped_session = SavedSession()
    mapped_session.snapshot = mapped_snapshot
    confirm_saved_sync(mapped_session, mapped_action, failed_result, original, out)
    mapped_fixture = fixture_js.replace(saved_session.scripts[1], mapped_session.scripts[1])
    mapped_fixture = mapped_fixture.replace('const saved = ' + json.dumps(snapshot, ensure_ascii=False) + ';',
                                          'const saved = ' + json.dumps(mapped_snapshot, ensure_ascii=False) + ';')
    mapped_fixture = mapped_fixture.split('(async()=>{', 1)[0] + r"""
(async()=>{
  assert.deepEqual(await confirm(fixture(false).bound),saved);
  for(const status of [403,404,200]) {
    const denied=fixture(false,false,false,status);
    await assert.rejects(()=>confirm(denied.bound),new RegExp('HTTP '+status));
    assert.deepEqual(denied.events.slice(-3),['close-download','unlisten','close']);
    assert.equal(denied.originalMutations(),0);
  }
  const path=saved.sections[0].url;
  saved.sections[0].url=path.replace('/posts/353/','/posts/150/');
  await assert.rejects(()=>confirm(fixture(false).bound),/Invalid section origin\/post\/path/);
  saved.sections[0].url='https://foreign.example'+path;
  await assert.rejects(()=>confirm(fixture(false).bound),/Invalid section origin\/post\/path/);
  saved.sections[0].url=path;
  saved.id=150;
  await assert.rejects(()=>confirm(fixture(false).bound),/Saved article identity differs/);
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
    generated.write_text(mapped_fixture, encoding='utf-8')
    subprocess.run(['node', str(generated)], check=True)

    # The definition page supplies the exact extracted body; the main page
    # retains only the hidden placeholder and the de-duplicated styles.
    definition = '<style>.definition { color: navy; }</style>\n<table><tr><td>Fixture definition</td></tr></table>'
    with_definition = note.replace('## 定义的组分概览', '## 定义\n\n' + definition + '\n\n## 定义的组分概览')
    placeholder = ('<h2 data-definition-library hidden>定义</h2>\n\n'
                   '<details data-definition-library hidden class="custom-details lazy-component-details" data-toggle-details '
                   'data-component-details-url="/nodes/api/posts/123/component-section/definitions/">\n'
                   '<summary data-toggle-summary>\n  <span class="icon">+</span>\n  <span class="text">\n'
                   '    <span class="open-text">点击收起详情</span>\n    <span class="close-text">点击查看详情</span>\n'
                   '  </span>\n</summary>\n<div class="lazy-component-details-status">点击后加载这一部分。</div>\n'
                   '<div class="lazy-component-details-body" hidden></div>\n</details>\n\n<style>.definition { color: navy; }</style>')
    extracted = snapshot['content'].replace('## 定义的组分概览', placeholder + '\n\n## 定义的组分概览')
    definition_library = {
        'url': 'http://localhost/nodes/post/123/definitions/', 'id': 123,
        'category': 'CHARLS', 'title': 'Fixture title', 'definitions_page': True,
        'public_url': '/nodes/post/123/',
        'content': '<a href="/nodes/post/123/">返回笔记</a>\n\n## 全部定义\n\n' + definition,
    }
    note_path.write_text(with_definition, encoding='utf-8')
    definition_action = copy.deepcopy(action)
    definition_action['payload']['note_sha256'] = hashlib.sha256(note_path.read_bytes()).hexdigest().upper()
    definition_session = SavedSession()
    definition_session.snapshot.update(content=extracted, definition_library=definition_library)
    assert confirm_saved_sync(definition_session, definition_action, failed_result, original, out)['ok']

    def reject_definition_change(change, expected_error):
        session = SavedSession()
        session.snapshot.update(content=extracted, definition_library=copy.deepcopy(definition_library))
        change(session.snapshot)
        try:
            confirm_saved_sync(session, definition_action, failed_result, original, out)
            raise AssertionError('Invalid definition library accepted')
        except ValueError as error:
            assert expected_error in str(error), error

    reject_definition_change(lambda s: s['definition_library'].update(content=s['definition_library']['content']+' changed'),
                             'Saved definition library content differs')
    reject_definition_change(lambda s: s.update(content=s['content'].replace('color: navy; }</style>\n\n## 定义的组分概览',
                                                                           'color: red; }</style>\n\n## 定义的组分概览')),
                             'Saved definition library styles or placement differ')
    reject_definition_change(lambda s: s.update(content=s['content'].replace('</details>\n\n<style>.definition',
                                                                           '</details>\n\n<p>unexpected</p>\n<style>.definition', 1)),
                             'Saved definition library has unexpected content')
    reject_definition_change(lambda s: s['definition_library'].update(content=s['definition_library']['content'].replace('/nodes/post/123/', '/nodes/post/999/', 1)),
                             'Saved definition library return link differs')
    reject_definition_change(lambda s: s.update(content=s['content'].replace('</summary>', '</summary><p>injected</p>', 1)),
                             'Saved definition library placeholder content differs')
    reject_definition_change(lambda s: s.update(content=s['content'].replace('/nodes/api/posts/123/component-section/definitions/',
                                                                           '/nodes/api/posts/999/component-section/definitions/', 1)),
                             'Saved definition library placeholder identity differs')

    definition_js = fixture_js.replace(saved_session.scripts[1], definition_session.scripts[1])
    definition_js = definition_js.replace('const library = null;', 'const library = ' + json.dumps(definition_library, ensure_ascii=False) + ';')
    definition_js = definition_js.split('(async()=>{', 1)[0] + r"""
(async()=>{
  saved.definitions_url='/nodes/post/123/definitions/';
  const downloads=['new-download','wait-download','download-0','save-0','wait-download','download-1','save-1','close-download'];
  const unloaded=fixture(false,true);
  const result=await confirm(unloaded.bound);
  assert.equal(result.definition_library.content,library.content);
  assert.deepEqual(unloaded.events,['new-page','listen','activate','goto','post','wait-controls','summary-0','summary-1',
    ...downloads,'goto-definitions','post','unlisten','close']);
  for (const state of ['loaded','loading','open']) {
    const inUse=fixture(false,true,state);
    assert.equal((await confirm(inUse.bound)).definition_library.content,library.content);
    assert.deepEqual(inUse.events,['new-page','listen','activate','goto','post','wait-controls','summary-0','summary-1',
      ...downloads,'goto-definitions','post','unlisten','close']);
  }
  const id=library.id; library.id=999;
  await assert.rejects(()=>confirm(fixture(false,true).bound),/Saved definition library identity differs/);
  library.id=id;
  const href=saved.definitions_url; saved.definitions_url='/nodes/post/999/definitions/';
  await assert.rejects(()=>confirm(fixture(false,true).bound),/Saved definition library link differs/);
  saved.definitions_url=href;
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
    generated.write_text(definition_js, encoding='utf-8')
    subprocess.run(['node',str(generated)],check=True)
    note_path.write_text(note, encoding='utf-8')
    generated.write_text(fixture_js, encoding='utf-8')

    rejected_result = {**failed_result, 'status':'SYNC_SAVE_REJECTED', 'error':'database is locked',
                       'save_response':{'http_status':500, 'status':'error', 'message':'database is locked'}}
    rejected_path = root / 'original-rejected-save.json'
    rejected_path.write_text(json.dumps(rejected_result), encoding='utf-8')
    rejected_bytes = rejected_path.read_bytes()
    manual = SavedSession()
    result = confirm_saved_sync(manual, action, rejected_result, rejected_path, out)
    assert result['status'] == 'ARTICLE_SAVED_CONFIRMED' and result['read_only']
    assert result['saved_content_verified'] and result['saved_attachment_hashes_verified']
    assert manual.scripts[0] == 'async page => ({url: page.url()})'
    assert len(manual.scripts) == 2 and rejected_path.read_bytes() == rejected_bytes
    # The same read-only browser implementation must isolate a saved article page
    # and reject an article with another local identity or database category.
    manual_js = generated.read_text(encoding='utf-8')
    manual_js = manual_js.replace(saved_session.scripts[1], manual.scripts[1])
    manual_js = manual_js.replace('const success=fixture(false);', 'const success=fixture(false,true);')
    manual_js = manual_js.replace('const failure=fixture(true);', 'const failure=fixture(true,true);')
    manual_js = manual_js.replace('const reused=fixture(false,true);', """
   const id=saved.id; saved.id=999;
   await assert.rejects(()=>confirm(fixture(false,true).bound),/Saved article identity differs/);
   saved.id=id;
   const category=saved.category; saved.category='ELSA';
   await assert.rejects(()=>confirm(fixture(false,true).bound),/Saved database differs/);
   saved.category=category;
   const reused=fixture(false,true);""")
    generated.write_text(manual_js, encoding='utf-8')
    subprocess.run(['node',str(generated)],check=True)
    editor = SavedSession()
    editor.current_url = payload['edit_url']
    result = confirm_saved_sync(editor, action, rejected_result, rejected_path, out)
    assert result['status'] == 'SYNC_SAVE_REJECTED' and len(editor.scripts) == 1
    assert rejected_path.read_bytes() == rejected_bytes

    missing = SavedSession()
    missing.snapshot['sections'] = missing.snapshot['sections'][:1]
    corrupted = SavedSession()
    corrupted.corrupt_attachment = True
    wrong_section = SavedSession()
    wrong_section.snapshot['sections'][1]['markdown'] += '\nwrong saved definition'
    wrong_styles = SavedSession()
    wrong_styles.snapshot['content'] = wrong_styles.snapshot['content'].replace('color: navy;', 'color: red;')
    incomplete_checks = SavedSession()
    incomplete_checks.observed = {**incomplete_checks.observed, 'verified':{'body_verified':True}}
    for session, expected_error in ((missing, 'Saved component section differs'),
                                    (corrupted, 'Saved attachment bytes differ'),
                                    (wrong_section, 'Saved lazy section differs'),
                                    (wrong_styles, 'Saved component styles differ'),
                                    (incomplete_checks, 'no complete pre-submit checks')):
        try:
            confirm_saved_sync(session, action, failed_result, original, out)
            raise AssertionError('Incomplete saved-state evidence accepted')
        except ValueError as error:
            assert expected_error in str(error), error
        assert session.operation_timeout == 40
        assert original.read_bytes() == original_bytes
    pending = SavedSession()
    pending.observed = {'state':'running', 'submission_requested':True}
    result = confirm_saved_sync(pending, action, failed_result, original, out)
    assert result['status'] == 'SYNC_ACTION_PENDING' and len(pending.scripts) == 1
    for malformed in ('## 定义的组分详情\n\n<details class="custom-details">no summary</details>',
                      '## 定义的组分详情\n\n<details class="custom-details"><summary>Title</summary>unclosed'):
        try:
            saved_note_sections(malformed)
            raise AssertionError('Malformed saved section accepted')
        except ValueError:
            pass


def exercise_website_workflow(root):
    """One entry point preserves the existing gate, receipts and closure boundaries."""
    import execution_report
    from types import SimpleNamespace
    from playwright_session_action import run_website_workflow

    def scenario(name, *, gate_error=False, prepare_result=None, preflight_result=None,
                 sync_result=None, fail_closure_once=False):
        case = root / name
        case.mkdir()
        intent = case / 'intent.json'
        intent_data = {'base_url': 'http://localhost:8000', 'post_id': '167', 'create': False}
        if name not in ('preflight-reentry', 'preflight-wrong-tab'):
            intent_data['edit_id'] = '366'
        intent.write_text(json.dumps(intent_data), encoding='utf-8')
        args = SimpleNamespace(action=intent, out=case / 'workflow.json',
            formal_dir=case / 'formal', process_dir=case, topic_id='068',
            topic_name='fixture', database='charls', website_title=None,
            directory_tag=None, cross_database_topic=None, taxonomy_plan=None,
            without_data_attachment=False, session='fixture',
            session_workdir=case, tab_id='fixture-target')
        calls = []
        report = {'run_id': 'fixture-run', 'status': 'running', 'stages': []}
        report_path = case / 'execution_report.json'
        closure_failures = [fail_closure_once]
        version = {'permit': 'permit-v1', 'content': 'content-v1', 'attachment': 'attachment-v1'}
        prepare_observations = []
        failed_start = [False]
        run_number = [1]
        preflight_calls = [0]

        def verify(arguments):
            if '--start-sync' in arguments:
                calls.append('start-sync')
                if name == 'stale-sync-result' and failed_start[0]:
                    failed_start[0] = False
                    raise ValueError('fixture failed before start-sync')
                for stage in report['stages']:
                    if stage['stage_id'] == 'website_preparation' and stage['status'] == 'running':
                        stage['status'] = 'completed'
                report['stages'].append({'stage_id':'website_sync', 'status':'running',
                                         'attempt':run_number[0], 'started_at':f'2026-01-01T00:00:{run_number[0]:02d}+00:00'})
                return {'ok': True, 'browser_action': {'kind':'sync-action'}}
            if '--base-url' in arguments:
                calls.append('preflight-action')
                return {'ok': True, 'browser_action': {'kind':'preflight-action'}}
            calls.append('readiness')
            if gate_error:
                raise ValueError('readiness refused')
            return {'ok': True, 'report_sha256': version['permit'],
                    'artifacts': {'note': version['content'], 'attachment': version['attachment']}}

        def begin(*unused):
            calls.append('begin-preparation')
            if report['status'] == 'completed':
                run_number[0] += 1
                report['run_id'] = f'fixture-run-{run_number[0]}'
            elif report['stages'] and report['stages'][-1].get('status') == 'failed':
                run_number[0] += 1
            report['status'] = 'running'
            if not any(s['stage_id'] == 'website_preparation' and s['status'] == 'running'
                       for s in report['stages']):
                report['stages'].append({'stage_id':'website_preparation', 'status':'running'})
            report_path.write_text('{}', encoding='utf-8')

        class FakeWorkflowSession:
            def __init__(self, session, workdir, code_path, config, tab_id):
                self.tab_id = tab_id
                self.code_path = code_path
            def code(self, code):
                calls.append('browser-preflight')
                preflight_calls[0] += 1
                if name in ('preflight-reentry', 'preflight-wrong-tab') and preflight_calls[0] == 1:
                    return {'ok':False, 'status':'FAILED'}
                return preflight_result or {'ok': True, 'status':'SYNC_TAB_READY'}

        def prepare(session, action, path):
            calls.append('prepare-editor')
            prepare_observations.append((path, session.tab_id, action['post_id']))
            if name in ('preflight-reentry', 'preflight-wrong-tab') and len(prepare_observations) > 1:
                return {'ok':False, 'status':'EDITOR_ALREADY_OPEN'}
            if name in ('preflight-reentry', 'preflight-wrong-tab', 'direct-rejected', 'rejected-save', 'manual-saved-after-rejection', 'manual-saved-after-observed-rejection'):
                scope = {'kind':'website-prepare', 'action_sha256':hashlib.sha256(
                    json.dumps(action, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()}
                receipt = {'receipt_id':'a' * 32, 'tab_id':session.tab_id, 'scope':scope}
                path.with_suffix('.browser.receipt.json').write_text(json.dumps(receipt), encoding='utf-8')
                ready_tab = 'recovered-target' if name == 'preflight-reentry' else session.tab_id
                return {'ok':True, 'status':'WEBSITE_EDITOR_READY', 'tab_id':ready_tab,
                        'authenticated':True, 'create':False, 'post_id':'167', 'edit_id':'366',
                        'title':'fixture', 'url':'http://localhost:8000/nodes/edit/366/',
                        'receipt_id':'a' * 32, 'operation_completed':True}
            if name == 'login-retry' and len(prepare_observations) > 1:
                return {'ok':True, 'status':'WEBSITE_EDITOR_READY', 'tab_id':'fixture-target'}
            return prepare_result or {'ok':True, 'status':'WEBSITE_EDITOR_READY', 'tab_id':'fixture-target',
                                      'post_id':'167', 'edit_id':'366',
                                      'url':'http://localhost:8000/nodes/edit/366/',
                                      'receipt_id':'original-prepare-receipt'}

        def sync(session, action, preflight):
            calls.append('run-sync')
            assert session.tab_id == ('recovered-target' if name == 'preflight-reentry' else 'fixture-target')
            assert action['kind'] == 'sync-action'
            assert preflight['kind'] == 'preflight-action'
            stage = report['stages'][-1]
            if name in ('direct-rejected', 'manual-saved-after-rejection') and calls.count('run-sync') == 1:
                return {'ok':False, 'status':'SYNC_SAVE_REJECTED', 'error':'database is locked',
                        'save_response':{'http_status':400,'status':'error','message':'database is locked'},
                        'sync_run_id':report['run_id'], 'sync_attempt':stage['attempt'],
                        'sync_started_at':stage['started_at']}
            if name in ('late-save', 'uncertain-save', 'rejected-save', 'manual-saved-after-observed-rejection', 'manual-closure', 'manual-closure-changed') and not (
                    (name.startswith('manual-closure') or name == 'rejected-save') and calls.count('run-sync') > 1):
                return {'ok':False, 'status':'SUBMISSION_UNCERTAIN',
                        'sync_run_id':report['run_id'], 'sync_attempt':stage['attempt'],
                        'sync_started_at':stage['started_at'],
                        'observation':{'receipt_id':'a' * 32, 'tab_id':session.tab_id}}
            return (None if name.startswith('manual-closure') or name in ('direct-rejected','rejected-save') else sync_result) or {'ok':True, 'status':'ARTICLE_PAGE_RETURNED',
                'sync_run_id':report['run_id'], 'sync_attempt':stage['attempt'],
                'sync_started_at':stage['started_at']}

        def observe(session, action, failed, wait_ms=0):
            calls.append('observe-original')
            assert wait_ms > 0
            assert failed['status'] == 'SUBMISSION_UNCERTAIN'
            assert failed['observation']['receipt_id'] == 'a' * 32
            if name == 'late-save':
                return {**failed, 'ok':True, 'status':'ARTICLE_PAGE_RETURNED',
                        'recovered_original_result':True}
            if name in ('rejected-save', 'manual-saved-after-observed-rejection'):
                return {**failed, 'ok':False, 'status':'SYNC_SAVE_REJECTED', 'error':'database is locked',
                        'save_response':{'http_status':400,'status':'error','message':'database is locked'}}
            return {**failed, 'ok':False, 'status':'SYNC_STILL_RUNNING', 'read_only':True}

        def finish_website(namespace):
            calls.append('finish-website')
            if name.startswith('manual-saved-after-'):
                confirmation = json.loads(namespace.result.read_text(encoding='utf-8'))
                original = Path(confirmation['original_result_path'])
                assert original.resolve() != namespace.result.resolve()
                assert json.loads(original.read_text(encoding='utf-8'))['status'] == 'SYNC_SAVE_REJECTED'
            if closure_failures[0]:
                closure_failures[0] = False
                raise ValueError('fixture closure failure')
            report['stages'][-1]['status'] = 'completed'

        def confirm_saved(session, action, failed, source, output):
            calls.append('confirm-saved')
            assert failed['status'] == 'SYNC_SAVE_REJECTED'
            if name.startswith('manual-saved-after-'):
                return {**failed, 'ok':True, 'status':'ARTICLE_SAVED_CONFIRMED', 'original_result_path':str(source.resolve())}
            return failed

        def finish_report(namespace):
            calls.append('finish-report')
            report['status'] = 'completed'

        def save_rejected(path, markdown_path, data):
            calls.append('finish-rejected')
            assert data is report and data['stages'][-1]['status'] == 'failed'
            report_path.write_text(json.dumps(data), encoding='utf-8')

        patches = [patch('prepare_website.browser_code', return_value='fixture'),
                   patch('playwright_session_action.website_verify_ready', side_effect=verify),
                   patch('playwright_session_action.Session', FakeWorkflowSession),
                   patch('playwright_session_action.run_website_prepare', side_effect=prepare),
                   patch('playwright_session_action.build_code', return_value='fixture'),
                   patch('playwright_session_action.run_sync', side_effect=sync),
                   patch('playwright_session_action.observe_sync', side_effect=observe),
                   patch('playwright_session_action.confirm_saved_sync', side_effect=confirm_saved),
                   patch('playwright_session_action.record_sync_resolution'),
                   patch.object(execution_report, 'paths', return_value=(report_path, case / 'other')),
                   patch.object(execution_report, 'load', side_effect=lambda path: report),
                   patch.object(execution_report, 'save', side_effect=save_rejected),
                   patch.object(execution_report, 'begin_website_preparation', side_effect=begin),
                   patch.object(execution_report, 'command_website_finish', side_effect=finish_website),
                   patch.object(execution_report, 'command_finish', side_effect=finish_report)]
        from contextlib import ExitStack
        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            first = run_website_workflow(args, {})
            first_calls = list(calls)
            if name == 'direct-rejected':
                # Earlier versions left a known rejection labelled as pending.
                previous = json.loads(args.out.read_text(encoding='utf-8'))
                previous.update(status='WEBSITE_RUN_OBSERVATION_REQUIRED', phase='sync')
                args.out.write_text(json.dumps(previous), encoding='utf-8')
                report['stages'][-1]['status'] = 'running'
                recovered = run_website_workflow(args, {})
                assert recovered['status'] == 'WEBSITE_RUN_SAVE_REJECTED'
                assert calls.count('run-sync') == 1 and 'observe-original' not in calls
            if name == 'preflight-wrong-tab':
                receipt_path = case / 'current_website_prepare.browser.receipt.json'
                receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
                receipt['tab_id'] = 'different-original-target'
                receipt_path.write_text(json.dumps(receipt), encoding='utf-8')
            second = run_website_workflow(args, {})
            after_second = list(calls)
            if not gate_error and name == 'success':
                assert first['status'] == second['status'] == 'WEBSITE_RUN_COMPLETED', (first, second, calls)
                assert first_calls == ['readiness', 'begin-preparation', 'prepare-editor',
                    'preflight-action', 'browser-preflight', 'start-sync', 'run-sync',
                    'finish-website', 'finish-report']
                assert after_second == first_calls + ['readiness'], 'completed reentry must not repeat any write'
                assert report['status'] == 'completed'
                for changed in ('content', 'attachment', 'permit'):
                    prior_calls = list(calls)
                    version[changed] += '-new'
                    fresh = run_website_workflow(args, {})
                    assert fresh['status'] == 'WEBSITE_RUN_COMPLETED'
                    assert calls[len(prior_calls):] == ['readiness', 'begin-preparation',
                        'prepare-editor', 'preflight-action', 'browser-preflight', 'start-sync',
                        'run-sync', 'finish-website', 'finish-report'], changed
            elif gate_error:
                assert first['phase'] == 'readiness' and not first['ok']
                assert calls == ['readiness', 'readiness'], 'failed gate must stop before browser work'
            elif name == 'login-retry':
                assert first['phase'] == 'prepare' and first['result']['status'] == 'LOGIN_REQUIRED'
                assert second['status'] == 'WEBSITE_RUN_COMPLETED'
                assert prepare_observations[0] == prepare_observations[1]
                assert calls.count('start-sync') == calls.count('run-sync') == 1
            elif name == 'preflight-reentry':
                assert first['phase'] == 'preflight' and not first['ok']
                assert second['status'] == 'WEBSITE_RUN_COMPLETED', (first, second, calls)
                assert len(prepare_observations) == 1, 'verified editor receipt must be reused'
                assert calls.count('browser-preflight') == 2
                assert calls.count('start-sync') == calls.count('run-sync') == 1
            elif name == 'preflight-wrong-tab':
                assert first['phase'] == 'preflight' and not first['ok']
                assert second['phase'] == 'prepare' and not second['ok']
                assert second['result']['status'] == 'EDITOR_ALREADY_OPEN'
                assert calls.count('browser-preflight') == 1
                assert 'start-sync' not in calls and 'run-sync' not in calls
            elif name == 'stale-sync-result':
                assert first['status'] == second['status'] == 'WEBSITE_RUN_COMPLETED'
                previous = (case / 'current_website_sync_result.json').read_bytes()
                version['content'] += '-new'
                failed_start[0] = True
                interrupted = run_website_workflow(args, {})
                assert not interrupted['ok'] and calls.count('run-sync') == 1
                assert (case / 'current_website_sync_result.json').read_bytes() == previous
                resumed = run_website_workflow(args, {})
                assert resumed['status'] == 'WEBSITE_RUN_COMPLETED', (interrupted, resumed, calls)
                assert calls.count('run-sync') == 2
                new_result = json.loads((case / 'current_website_sync_result.json').read_text(encoding='utf-8'))
                old_result = json.loads(previous)
                assert (new_result['sync_run_id'], new_result['sync_attempt'], new_result['sync_started_at']) != (
                    old_result['sync_run_id'], old_result['sync_attempt'], old_result['sync_started_at'])
            elif name == 'late-save':
                assert first['status'] == second['status'] == 'WEBSITE_RUN_COMPLETED', (first, second, calls)
                assert calls.count('run-sync') == calls.count('observe-original') == 1
                assert calls.count('finish-website') == calls.count('finish-report') == 1
                assert first_calls.index('run-sync') < first_calls.index('observe-original') < first_calls.index('finish-website')
                original = json.loads((case / 'current_website_sync_result.json').read_text(encoding='utf-8'))
                observed = json.loads((case / 'current_website_observation.json').read_text(encoding='utf-8'))
                assert original['status'] == 'SUBMISSION_UNCERTAIN'
                assert observed['status'] == 'ARTICLE_PAGE_RETURNED'
            elif name.startswith('manual-saved-after-'):
                assert first['status'] == 'WEBSITE_RUN_SAVE_REJECTED'
                if fail_closure_once:
                    assert second['status'] == 'WEBSITE_RUN_CLOSURE_REQUIRED'
                    second = run_website_workflow(args, {})
                assert second['status'] == 'WEBSITE_RUN_COMPLETED', (second, calls)
                assert calls.count('run-sync') == calls.count('start-sync') == 1
                assert calls.count('confirm-saved') == 1 and len(prepare_observations) == 1
                assert calls.count('observe-original') == (name == 'manual-saved-after-observed-rejection')
            elif name in ('direct-rejected', 'rejected-save'):
                assert first['status'] == 'WEBSITE_RUN_SAVE_REJECTED', (first, calls)
                assert first['next_action'] == 'retry_same_workflow' and first_calls.count('run-sync') == 1
                assert second['status'] == 'WEBSITE_RUN_COMPLETED', (second, calls)
                assert calls.count('run-sync') == 2, 'A new invocation may retry a confirmed failure'
                assert calls.count('observe-original') == (name == 'rejected-save')
                assert calls.count('finish-rejected') == (2 if name == 'direct-rejected' else 1)
                assert len(prepare_observations) == 1, 'Retry reuses the original editor preparation'
                failed = next(s for s in report['stages'] if s.get('status') == 'failed')
                assert failed['browser_result']['save_response']['message'] == 'database is locked'
                assert failed['browser_result']['sync_attempt'] == 1
                assert report['stages'][-1]['attempt'] == 2
            elif name in ('manual-closure', 'manual-closure-changed'):
                assert first['status'] == second['status'] == 'WEBSITE_RUN_OBSERVATION_REQUIRED'
                assert calls.count('run-sync') == 1
                # A manual, independently verified standard result for this exact attempt
                # closes the report; the workflow must recover without resubmission.
                stage = report['stages'][-1]
                manual = {'ok':True, 'status':'ARTICLE_PAGE_RETURNED',
                          'sync_run_id':report['run_id'], 'sync_attempt':stage['attempt'],
                          'sync_started_at':stage['started_at']}
                standard = case / 'website_sync_result.json'
                standard.write_text(json.dumps({**manual, 'sync_attempt':999}), encoding='utf-8')
                stage['status'] = 'completed'
                report['status'] = 'completed'
                mismatch = run_website_workflow(args, {})
                assert mismatch['status'] == 'WEBSITE_RUN_OBSERVATION_REQUIRED'
                assert calls.count('run-sync') == 1, 'an older successful attempt cannot close this attempt'
                standard.write_text(json.dumps(manual), encoding='utf-8')
                original_path = case / 'current_website_sync_result.json'
                original = json.loads(original_path.read_text(encoding='utf-8'))
                original.update(ok=False, status='SYNC_SAVE_REJECTED', error='database is locked')
                original_path.write_text(json.dumps(original), encoding='utf-8')
                if name == 'manual-closure-changed':
                    version['content'] += '-new'
                recovered = run_website_workflow(args, {})
                assert recovered['status'] == 'WEBSITE_RUN_COMPLETED', recovered
                if name == 'manual-closure':
                    assert calls.count('run-sync') == 1
                    version['content'] += '-new'
                    fresh = run_website_workflow(args, {})
                    assert fresh['status'] == 'WEBSITE_RUN_COMPLETED'
                assert calls.count('run-sync') == 2
            elif prepare_result:
                assert first['phase'] == 'prepare' and not first['ok']
                assert first_calls == ['readiness', 'begin-preparation', 'prepare-editor']
                assert after_second == first_calls + ['readiness', 'begin-preparation', 'prepare-editor']
                assert prepare_observations[0] == prepare_observations[1], 'pending preparation must reuse its receipt path and tab'
                assert first['result']['receipt_id'] == second['result']['receipt_id']
                assert 'start-sync' not in calls and 'run-sync' not in calls
            elif preflight_result:
                assert first['phase'] == 'preflight' and not first['ok']
                assert 'start-sync' not in calls and 'run-sync' not in calls
            elif sync_result:
                assert first['status'] == second['status'] == 'WEBSITE_RUN_OBSERVATION_REQUIRED'
                assert calls.count('run-sync') == 1 and calls.count('observe-original') == 2
                assert 'finish-website' not in calls and 'finish-report' not in calls
                original_output = args.out.read_bytes()
                original_receipt = (case / 'current_website_sync_result.json').read_bytes()
                version['content'] += '-new'
                changed = run_website_workflow(args, {})
                assert changed['status'] == 'WEBSITE_RUN_OBSERVATION_REQUIRED'
                assert args.out.read_bytes() == original_output
                assert (case / 'current_website_sync_result.json').read_bytes() == original_receipt
                args.out = case / 'different-output.json'
                other = run_website_workflow(args, {})
                assert other['status'] == 'WEBSITE_RUN_OBSERVATION_REQUIRED'
                assert calls.count('run-sync') == calls.count('start-sync') == 1
                assert (case / 'current_website_sync_result.json').read_bytes() == original_receipt
            elif fail_closure_once:
                assert first['status'] == 'WEBSITE_RUN_CLOSURE_REQUIRED'
                assert second['status'] == 'WEBSITE_RUN_COMPLETED'
                assert after_second == first_calls + ['readiness', 'finish-website', 'finish-report']
                assert calls.count('start-sync') == calls.count('run-sync') == 1
                assert report['status'] == 'completed'

    scenario('success')
    scenario('manual-saved-after-rejection')
    scenario('manual-saved-after-observed-rejection', fail_closure_once=True)
    scenario('gate-denied', gate_error=True)
    scenario('prepare-pending', prepare_result={'ok':False, 'status':'WEBSITE_PREPARE_PENDING',
                                                'receipt_id':'original-prepare-receipt'})
    scenario('login-retry', prepare_result={'ok':False, 'status':'LOGIN_REQUIRED'})
    scenario('preflight-reentry')
    scenario('preflight-wrong-tab')
    scenario('stale-sync-result')
    scenario('preflight-failed', preflight_result={'ok':False, 'status':'FAILED'})
    scenario('uncertain-save', sync_result={'ok':False, 'status':'SUBMISSION_UNCERTAIN'})
    scenario('rejected-save', sync_result={'ok':False, 'status':'SUBMISSION_UNCERTAIN'})
    scenario('direct-rejected')
    scenario('late-save', sync_result={'ok':False, 'status':'SUBMISSION_UNCERTAIN'})
    scenario('manual-closure', sync_result={'ok':False, 'status':'SUBMISSION_UNCERTAIN'})
    scenario('manual-closure-changed', sync_result={'ok':False, 'status':'SUBMISSION_UNCERTAIN'})
    scenario('closure-retry', fail_closure_once=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-session")
    parser.add_argument("--session-workdir", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        exercise_website_workflow(root)
        action = build_download_browser_action("http://localhost:8000", "charls", "test", 2, root / "attempt.json")
        code = build_code(action, "download", None, root / "download.zip")
        fixture = r'''
const assert = require('node:assert/strict');
const calls = [];
const handlers = {};
const realTimer = globalThis.setTimeout;
globalThis.setTimeout = (fn, ms) => realTimer(fn, ms === 30000 ? 5 : ms);
const event = {saveAs: async path => {assert.ok(path.endsWith('download.zip')); calls.push('save');}};
const final = {count: async () => 1, click: async options => {assert.equal(options.timeout,10000); calls.push('click'); handlers.download(event);}};
const modal = {getAttribute: async () => 'display: block', waitFor: async () => {}, locator: () => final};
const page = {
  evaluate: async (fn, arg) => fn(arg),
  url: () => 'http://localhost:8000/home/charls/',
  locator: selector => selector === '#tag-area .tag' ? {count: async () => 2} : selector === '#download-modal' ? modal : {count: async () => 1},
  on: (name, fn) => {handlers[name]=fn; if(name==='download')calls.push('wait');},
  off: (name) => {delete handlers[name];},
  waitForEvent: async (name, options) => {
    assert.equal(name, 'download'); assert.equal(options.timeout, 30000); calls.push('wait');
    return {saveAs: async path => {assert.ok(path.endsWith('download.zip')); calls.push('save');}};
  }
};
'''
        script = root / "test.cjs"
        script.write_text(fixture + "\n(" + code + ")(page).then(result => {\n"
                          "assert.equal(result.status, 'DOWNLOAD_FILE_READY');\n"
                          "assert.deepEqual(calls, ['wait','click','save']);\n"
                          "}).catch(error => {console.error(error);process.exitCode=1;});", encoding="utf-8")
        subprocess.run(["node", str(script)], check=True)
        assert not (root / "attempt.json").exists(), "CLI action must not import fs or claim twice"

        failure_cases = root / "download-failures.cjs"
        failure_cases.write_text(fixture + "\nconst run = " + code + r""";
(async () => {
  const before = {...page, locator: () => {throw Error('page unavailable before click');}};
  const notClicked = await run(before);
  assert.equal(notClicked.status, 'DOWNLOAD_NOT_CLICKED');
  assert.equal(notClicked.click_requested, false);
  assert.equal(notClicked.operation_completed, true);
  assert.equal(notClicked.next_action, 'fix_cause_then_prepare_new_attempt');
  assert.deepEqual(calls, []);
  const busy = {...page, [Symbol.for('dbCodeBook.downloadCapture')]: {attempt_id:'earlier',state:'waiting'}};
  const blocked = await run(busy);
  assert.equal(blocked.status, 'DOWNLOAD_NOT_CLICKED');
  assert.equal(blocked.click_requested, false);
  assert.deepEqual(calls, []);
  final.click = async () => {calls.push('click'); throw Error('click response lost');};
  const uncertain = await run({...page, waitForEvent: async () => {throw Error('no event');}});
  assert.equal(uncertain.status, 'DOWNLOAD_EVENT_PENDING');
  assert.equal(uncertain.allow_new_export, false);
  assert.deepEqual(calls, ['wait','click']);
  calls.length = 0;
  final.click = async () => {calls.push('click'); handlers.download({saveAs:async()=>{throw Error('save failed');}});};
  const saveFailure = await run({...page});
  assert.equal(saveFailure.status, 'DOWNLOAD_PATH_UNAVAILABLE');
  assert.equal(saveFailure.allow_new_export, false);
  assert.deepEqual(calls, ['wait','click']);
})().catch(error => {console.error(error);process.exitCode=1;});
""", encoding='utf-8')
        subprocess.run(['node', str(failure_cases)], check=True)
        try:
            build_code({"preload_sha256": "wrong"}, "sync", {"preload_sha256": "other"}, root / "x")
            raise AssertionError("Mismatched preflight accepted")
        except ValueError:
            pass
        exercise_current_target_first(root)
        exercise_session_budget(root)
        exercise_prepare_reentry(root)
        exercise_prepare_closed_target(root)
        exercise_prepare_python_receipt(root)
        exercise_sync_receipts(root)
        # File selection returns before client-side parsing finishes. A slower first
        # file must finish rendering before a faster second file can be selected.
        upload_code = []
        bound = Session("fixture", root, root / "upload.js", tab_id="bound")
        bound.code = lambda code: upload_code.append(code) or {"ok": True}
        for name in ("large.xlsx", "small.xlsx"):
            item = root / name
            item.write_bytes(b"fixture")
            bound.upload("#documents-sidebar-input", item)
        waiting = root / "upload-wait.cjs"
        waiting.write_text("""
const assert = require('node:assert/strict');
let names = [], pending = false, waits = 0;
global.document = {querySelector: () => ({get innerText() { return names.join('\\n'); }})};
const page = {
  evaluate: async fn => fn(),
  locator: () => ({setInputFiles: async path => {
    assert.equal(pending, false, 'Previous file is still being processed');
    pending = true;
    setTimeout(() => {names.push(path.split(/[\\\\/]/).pop()); pending = false;}, 20);
  }}),
  waitForFunction: async (fn, expected, options) => {
    waits++;
    assert.equal(options.timeout, 60000);
    for (let i=0;i<100;i++) {
      if (fn(expected)) return;
      await new Promise(resolve => setTimeout(resolve, 2));
    }
    throw Error('Attachment did not finish');
  }
};
(async () => {
""" + "\n".join("await (" + code + ")(page);" for code in upload_code) + """
  assert.deepEqual(names, ['large.xlsx', 'small.xlsx']);
  assert.equal(waits, 2);
})().catch(error => {console.error(error);process.exitCode=1;});
""", encoding="utf-8")
        subprocess.run(["node", str(waiting)], check=True)
        exercise_body_import(root)
        calls = []
        operations = []
        fake_clock = {"time": 0}
        class FakeSession:
            def __init__(self):
                self.tab_id = "fixture-target"
                self.last_receipt_id = None
                self.code_calls = 0
                self.submit_ok = True
            def record(self, name):
                calls.append(name)
                self.last_receipt_id = format(len(operations) + 1, '032x')
                operations.append((name, self.operation_timeout, self.deadline,
                                   self.retain_receipts, dict(self.receipt_scope)))
                fake_clock["time"] += 25
            def code(self, code):
                self.record('code')
                self.code_calls += 1
                if self.code_calls == 1:
                    return {"phase": "body"}
                if self.code_calls == 2:
                    return {"phase": "submit", "keep": 0}
                return {"ok": self.submit_ok, "status": "ARTICLE_PAGE_RETURNED" if self.submit_ok else "SYNC_SAVE_REJECTED",
                        "sync_run_id": "fixture-run", "sync_attempt": 1,
                        "sync_started_at": "fixture-time"}
            def upload(self, selector, path):
                self.record(selector)
            def discard(self, url):
                calls.append('discard')
                raise AssertionError('A failed transport must be observed before discard')
        files = [root / name for name in ("note.md", "data.xlsx", "book.xlsx")]
        for item in files:
            item.write_bytes(b"stable fixture")
        signature = hashlib.sha256(b"stable fixture").hexdigest().upper()
        website = {"payload": {"note": str(files[0]), "note_sha256": signature,
                   "sync_run_id": "fixture-run", "sync_attempt": 1, "sync_started_at": "fixture-time",
                   "preload_sha256": "fixture-helper",
                   "edit_url": "editor", "attachments": [{"path": str(p), "sha256": signature} for p in files[1:]]},
                   "existing_tab_match": ["editor"]}
        with patch('playwright_session_action.build_code'), patch(
                'playwright_session_action.time.monotonic', lambda: fake_clock["time"]):
            successful = FakeSession()
            result = run_sync(successful, website, {"preload_script": ""})
            assert result["ok"]
            assert calls == ['code', '#content-import-input', 'code', '#documents-sidebar-input', '#documents-sidebar-input', 'code']
            assert [item[1] for item in operations] == [40, 40, 40, 65, 65, 40]
            assert all(item[2] is None and item[3] for item in operations)
            assert fake_clock['time'] > 60, 'Independent phase budgets must survive a total over 60 seconds'
            assert not successful.retain_receipts and successful.operation_timeout == 40
            calls.clear()
            rejected = FakeSession()
            rejected.submit_ok = False
            result = run_sync(rejected, website, {"preload_script": ""})
            assert result['status'] == 'SYNC_SAVE_REJECTED'
            assert result['observation']['receipt_id'] == rejected.last_receipt_id
            assert result['observation']['step'] == 'submit'
            assert result['phase_timings_ms']['submit'] == 25000
            assert set(result['phase_cli_calls_ms']) == set(result['phase_timings_ms'])
            assert not rejected.retain_receipts and rejected.operation_timeout == 40
            calls.clear()
            failed = FakeSession()
            def fail_upload(selector, path):
                failed.record(selector)
                raise RuntimeError('fixture failure')
            failed.upload = fail_upload
            result = run_sync(failed, website, {"preload_script": ""})
            assert calls == ['code', '#content-import-input']
            assert not result["recovery_attempted"] and not result["recovery_confirmed"]
            assert not result["editor_page_restored"] and result["recovery_scope"] == 'editor_page_only'
            assert result["content_rollback_status"] == 'NOT_VERIFIED' and not result['ok']
            assert result['observation']['receipt_id'] == failed.last_receipt_id
            assert result['observation']['tab_id'] == failed.tab_id
            assert result['observation']['step'] == 'body_import'
            assert result['observation']['scope']['step'] == 'body_import'
            assert result['phase_timings_ms'] == {'prepare': 25000, 'body_import': 25000}
            assert result['next_action'] == 'sync-observe'
            calls.clear()
            uncertain = FakeSession()
            original = uncertain.code
            def fail_submit(code):
                if uncertain.code_calls == 2:
                    uncertain.record('code')
                    raise RuntimeError('submit response lost')
                return original(code)
            uncertain.code = fail_submit
            result = run_sync(uncertain, website, {"preload_script": ""})
            assert result["status"] == 'SUBMISSION_UNCERTAIN' and 'discard' not in calls
            assert not result['recovery_attempted'] and not result['editor_page_restored']
            assert result['content_rollback_status'] == 'NOT_VERIFIED'
            assert result['sync_run_id'] == 'fixture-run' and result['sync_attempt'] == 1
            assert result['sync_started_at'] == 'fixture-time'
            assert result['observation']['step'] == 'submit'
            submission_failure = copy.deepcopy(result)
            timed_out = FakeSession()
            def timeout_upload(selector, path):
                raise TimeoutError("upload timed out")
            timed_out.upload = timeout_upload
            timeout_result = run_sync(timed_out, website, {"preload_script": ""})
            assert timeout_result["next_action"] == "sync-observe"
            assert timeout_result["save_check_required_before_retry"] is False
            assert not timeout_result["ok"]
            timed_submit = FakeSession()
            original_submit = timed_submit.code
            def timeout_submit(code):
                if timed_submit.code_calls == 2:
                    raise TimeoutError('save response timed out')
                return original_submit(code)
            timed_submit.code = timeout_submit
            timeout_result = run_sync(timed_submit, website, {"preload_script": ""})
            assert timeout_result['status'] == 'SUBMISSION_UNCERTAIN'
            assert timeout_result['next_action'] == 'sync-observe'
            assert timeout_result['save_check_required_before_retry'] is True
            for item in files:
                calls.clear()
                item.write_bytes(b"changed after readiness")
                result = run_sync(FakeSession(), website, {"preload_script": ""})
                assert result["status"] == "SYNC_FAILED" and "SYNC_INPUT_CHANGED" in result["error"]
                assert calls == [] and not result["recovery_attempted"]
                item.write_bytes(b"stable fixture")
            calls.clear()
            changed_during_upload = FakeSession()
            def upload_then_change(selector, path):
                changed_during_upload.record(selector)
                files[2].write_bytes(b"changed during sync")
            changed_during_upload.upload = upload_then_change
            result = run_sync(changed_during_upload, website, {"preload_script": ""})
            assert result["status"] == "SYNC_FAILED" and not result["recovery_attempted"]
            assert calls.count('code') == 2 and 'discard' not in calls
            files[2].write_bytes(b"stable fixture")
            calls.clear()
            unbound = FakeSession()
            unbound.tab_id = None
            try:
                run_sync(unbound, website, {"preload_script": ""})
                raise AssertionError('Unbound synchronization started')
            except ValueError as exc:
                assert 'bound tab' in str(exc)
            assert calls == [], 'Missing binding must stop before browser access'
        exercise_sync_observation(root, website, submission_failure)
        exercise_late_success_response(root)
        exercise_saved_confirmation(root, website, submission_failure)
    if args.live_session:
        args.out.mkdir(parents=True, exist_ok=True)
        target = args.out / "fixture-download.zip"
        action = build_download_browser_action("http://skill-test.invalid", "charls", "fixture", 2, args.out / "unused-attempt.json")
        generated = build_code(action, "download", None, target)
        content = b"local browser transport fixture; not dbCodeBook data"
        html = '<div id="tag-area"><span class="tag">a</span><span class="tag">b</span></div>'
        html += '<button aria-label="下载数据">Open</button><div id="download-modal" style="display: block">'
        html += '<button class="bili-btn confirm" onclick="document.getElementById(\'payload\').click()">Download</button></div>'
        html += '<a id="payload" download="fixture.zip" href="data:application/zip;base64,' + base64.b64encode(content).decode() + '">fixture</a>'
        browser_code = '''async (page) => {
const fixture = await page.context().newPage();
try {
  await fixture.route('http://skill-test.invalid/**', route => route.fulfill({contentType: 'text/html; charset=utf-8', body: HTML}));
  await fixture.goto('http://skill-test.invalid/home/charls/');
  const result = await (GENERATED)(fixture);
  await fixture.setContent('<input type="file" id="upload">');
  const chooserPromise = fixture.waitForEvent('filechooser');
  await fixture.locator('#upload').click();
  await (await chooserPromise).setFiles([TARGET]);
  const count = await fixture.locator('#upload').evaluate(el => el.files.length);
  if (count !== 1) throw new Error('File chooser did not accept fixture');
  return {...result, native_filechooser: true};
} finally { await fixture.close(); }
}'''.replace('HTML', json.dumps(html)).replace('GENERATED', generated).replace('TARGET', json.dumps(str(target.resolve())))
        code_file = args.out / "transport-fixture.js"
        code_file.write_text(browser_code, encoding="utf-8")
        npx = shutil.which("npx.cmd") or shutil.which("npx")
        run = subprocess.run([npx, "--yes", "--package", "@playwright/cli", "playwright-cli", "-s=" + args.live_session,
                              "--raw", "run-code", "--filename", str(code_file.resolve())],
                             cwd=args.session_workdir, capture_output=True, encoding="utf-8", timeout=60)
        if run.returncode:
            raise RuntimeError(run.stdout + run.stderr)
        result = json.loads(run.stdout)
        assert result["ok"] and result["native_filechooser"]
        assert target.read_bytes() == content
        (args.out / "transport-fixture-result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print("LIVE_EDGE_DOWNLOAD_AND_FILECHOOSER_PASS (local fixture, no paid website action)")
    print("PLAYWRIGHT_SESSION_ACTION_PASS")


if __name__ == "__main__":
    main()
