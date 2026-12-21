"""Run prepared browser actions in an existing extension-free Playwright CLI session."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import re
import time
import uuid
import tempfile
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit
from skill_config import load_config, playwright_command, database_url


@contextmanager
def temporary_browser_script(code):
    with tempfile.TemporaryDirectory(prefix='dbcodebook-browser-') as folder:
        path = Path(folder) / 'action.js'
        path.write_text(code, encoding='utf-8')
        yield path


ADAPTER = r'''
const dbCodeBookParseUrl = value => page.evaluate(value => {
  const url = new URL(value);
  url.hash = "";
  return {origin: url.origin, pathname: url.pathname, href: url.href};
}, value);
const setTimeout = (callback, ms) => page.waitForTimeout(ms).then(callback);
const convertOptions = options => {
  if (!options || typeof options !== "object" || Array.isArray(options)) return options;
  const {timeoutMs, ...rest} = options;
  return timeoutMs === undefined ? rest : {...rest, timeout: timeoutMs};
};
const wrapLocator = locator => new Proxy(locator, {get(target, key) {
  if (typeof target[key] !== "function") return target[key];
  return (...args) => {
    const result = target[key](...args.map(convertOptions));
    return result && typeof result.click === "function" ? wrapLocator(result) : result;
  };
}});
const wrapPage = p => ({
  url: () => p.url(), goto: url => p.goto(url),
  playwright: {
    locator: selector => wrapLocator(p.locator(selector)),
    getByRole: (role, options) => wrapLocator(p.getByRole(role, options)),
    evaluate: (...args) => p.evaluate(...args),
    waitForLoadState: ({state, ...options}) => p.waitForLoadState(state, convertOptions(options)),
    waitForURL: (url, options) => p.waitForURL(url, convertOptions(options)),
    waitForResponse: (predicate, options) => p.waitForResponse(predicate, convertOptions(options)),
    waitForEvent: async (name, options) => {
      if (name === "download" && typeof downloadAttemptId !== 'undefined') {
        const record = downloadCapture(p, downloadAttemptId, downloadTarget);
        await record.wait(convertOptions(options).timeout);
        if (record.state === 'ready') return {path: async () => record.target};
        // The receiver remains attached. A later CLI call observes this attempt without clicking.
        throw new Error('DOWNLOAD_RECEIVER_PENDING: ' + record.state);
      }
      const event = await p.waitForEvent(name, convertOptions(options));
      if (name !== "download") return event;
      return {path: async () => {
        await event.saveAs(downloadTarget);
        return downloadTarget;
      }};
    }
  }
});
const dbCodeBookBrowser = {tabs: {
  selected: async () => wrapPage(page),
  list: async () => typeof dbCodeBookBoundPage !== 'undefined'
    ? [{id: 'bound', url: page.url()}]
    : page.context().pages().map((p, i) => ({id: String(i), url: p.url()})),
  get: async id => {
    if (typeof dbCodeBookBoundPage !== 'undefined') {
      if (id !== 'bound') throw new Error('Tab is outside this task binding');
      return wrapPage(page);
    }
    return wrapPage(page.context().pages()[Number(id)]);
  }
}};
let actionResult;
const nodeRepl = {write: value => {actionResult = JSON.parse(value);}};
'''


def bind_code(code, tab_id, receipt_id=None, expires_at_ms=None, retain_receipt=False, receipt_scope=None,
              recovery_url=None):
    if not tab_id:
        return code
    return """async defaultPage => {
      let selected;
      const bindingWarnings = [];
      const targetKey = Symbol.for('dbCodeBook.targetId');
      const context = defaultPage.context();
      const targetsKey = Symbol.for('dbCodeBook.boundTargets');
      const targets = context[targetsKey] || (context[targetsKey] = new Map());
      const wanted = %s, receiptId = %s, scope = %s, recoveryUrl = %s;
      const receiptsKey = Symbol.for('dbCodeBook.syncReceipts');
      const receipts = context[receiptsKey] || (context[receiptsKey] = new Map());
      const preparing = scope?.kind === 'website-prepare';
      const priorPreparation = () => {
        if (!preparing) return null;
        if (receipts.has(receiptId)) {
          const earlier = receipts.get(receiptId);
          if (earlier.tab_id !== wanted || JSON.stringify(earlier.scope) !== JSON.stringify(scope))
            throw new Error('Preparation receipt identity differs; do not replay');
          return earlier;
        }
        const bound = targets.get(wanted);
        const active = [...receipts.values()].find(r => (r.tab_id === wanted ||
          (bound && (targets.get(r.tab_id) === bound || r.tab_id === bound[targetKey]))) &&
          (r.state === 'running' || (r.scope?.step === 'submit' &&
           r.submission_requested !== false && !r.resolution &&
           r.result?.status !== 'ARTICLE_PAGE_RETURNED' && r.result?.status !== 'SYNC_SAVE_REJECTED')));
        if (active) throw new Error('BOUND_ACTION_PENDING: observe original receipt ' + active.id);
        return null;
      };
      const previous = priorPreparation();
      if (previous) return await previous.operation;
      const expiresAt = %s;
      if (expiresAt && Date.now() >= expiresAt) throw new Error('Bound action expired before execution; action was not started');
      const known = targets.get(wanted);
      const pages = context.pages();
      const cached = pages.find(p => p[targetKey] === wanted);
      const candidates = [...new Set([cached, defaultPage, ...pages].filter(Boolean))];
      for (const candidate of candidates) {
        if (candidate.isClosed()) continue;
        if (!candidate[targetKey]) {
          const cdp = await defaultPage.context().newCDPSession(candidate);
          try { candidate[targetKey] = (await cdp.send('Target.getTargetInfo')).targetInfo.targetId; }
          finally {
            let timer;
            try {
              await Promise.race([cdp.detach(), new Promise((_, reject) => {
                timer = setTimeout(() => reject(new Error('CDP detach timed out')), 2000);
              })]);
            } catch (error) {
              bindingWarnings.push({target_id: candidate[targetKey] || null, cleanup_error: String(error)});
            } finally { clearTimeout(timer); }
          }
        }
        if (candidate[targetKey] === %s) { selected = candidate; break; }
      }
      let recovered = false;
      if (!selected && preparing && recoveryUrl && known) {
        if (known.isClosed()) {
          selected = await context.newPage();
          targets.set(wanted, selected);
        } else if (pages.includes(known)) {
          // This page was created by an earlier recovery of this same binding.
          selected = known;
        }
        recovered = !!selected;
        if (selected && !selected[targetKey]) {
          const cdp = await context.newCDPSession(selected);
          try {selected[targetKey] = (await cdp.send('Target.getTargetInfo')).targetInfo.targetId;}
          finally {await cdp.detach();}
        }
      }
      if (!selected) throw new Error('Bound tab is closed or unavailable; do not select another tab');
      targets.set(selected[targetKey], selected);
      const concurrent = priorPreparation();
      if (concurrent) return await concurrent.operation;
      if (expiresAt && Date.now() >= expiresAt) throw new Error('Bound action expired before execution; action was not started');
      const dbCodeBookBoundPage = selected;
      const cancellations = [], pending = [];
      const onDialog = dialog => {
        if (dialog.type() !== 'confirm' || !/清空[^\\r\\n]*标签/.test(dialog.message())) return;
        const record = {type: 'confirm', message: dialog.message(), action: 'dismiss', confirmed: false};
        cancellations.push(record);
        pending.push(dialog.dismiss().then(() => {record.confirmed = true;},
          error => {record.error = String(error);}));
      };
      selected.on('dialog', onDialog);
      const dbCodeBookOperationReceipt = {id:receiptId, tab_id:%s, scope:%s,
        state:'running', started_at:new Date().toISOString(), submission_requested:null};
      if (%s) {
        receipts.set(receiptId, dbCodeBookOperationReceipt);
      }
      const operation = (async () => { try {
        if (recovered && selected.url() === 'about:blank') {
          try {
            await selected.goto(recoveryUrl, {waitUntil:'commit', timeout:Math.max(1, expiresAt-Date.now())});
          } catch (error) {
            if (!/timeout|timed out/i.test(String(error)) || selected.url() !== recoveryUrl) throw error;
          }
        }
        const result = await (%s)(selected);
        if (preparing && result && typeof result === 'object') {
          result.tab_id = selected[targetKey];
          result.binding_recovered = recovered;
        }
        await Promise.all(pending);
        if (cancellations.some(item => !item.confirmed)) throw new Error('Native dialog cancellation failed: ' + JSON.stringify(cancellations));
        if (bindingWarnings.length && result && typeof result === 'object' && !Array.isArray(result)) {
          result.binding_cleanup_warnings = bindingWarnings;
        }
        if (!cancellations.length) return result;
        return result && typeof result === 'object' && !Array.isArray(result)
          ? {...result, native_dialogs: cancellations} : {result, native_dialogs: cancellations};
      } catch (error) {
        if (preparing) return {ok:false, status:'WEBSITE_PREPARE_INCOMPLETE',
          error:String(error), tab_id:selected[targetKey], binding_recovered:recovered};
        throw error;
      } finally { selected.off('dialog', onDialog); } })();
      dbCodeBookOperationReceipt.operation = operation;
      operation.then(result => Object.assign(dbCodeBookOperationReceipt,
        {state:'completed', result, finished_at:new Date().toISOString()}), error =>
        Object.assign(dbCodeBookOperationReceipt,
          {state:'failed', error:String(error), finished_at:new Date().toISOString()}));
      if (receiptId) selected[Symbol.for('dbCodeBook.boundAction')] = dbCodeBookOperationReceipt;
      return await operation;
    }""" % (json.dumps(tab_id), json.dumps(receipt_id), json.dumps(receipt_scope), json.dumps(recovery_url),
           json.dumps(expires_at_ms), json.dumps(tab_id), json.dumps(tab_id),
           json.dumps(receipt_scope), str(bool(retain_receipt)).lower(), code)


def read_action(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return data.get("browser_action", data)


def cli_action_result(result):
    """Keep structured failure evidence even when the CLI exits unsuccessfully."""
    for stream in (result.stdout, result.stderr):
        try:
            payload = json.loads(stream.strip())
        except (json.JSONDecodeError, AttributeError):
            continue
        if isinstance(payload, dict) and isinstance(payload.get("ok"), bool):
            if result.returncode and payload["ok"]:
                break
            return payload
    return {"ok": False, "status": "CLI_ACTION_UNCERTAIN",
            "allow_new_export": False, "cli_returncode": result.returncode,
            "message": result.stdout + result.stderr}


def build_code(action: dict, mode: str, preflight: dict | None, download_target: Path) -> str:
    if mode == "preflight":
        script = action["preload_script"]
    elif mode == "sync":
        if not preflight or action["preload_sha256"] != preflight["preload_sha256"]:
            raise ValueError("Website preflight and submission helper hashes differ")
        helper = preflight["preload_script"].split("\nvar dbCodeBookSyncPreflightTab =", 1)[0]
        if hashlib.sha256(helper.encode("utf-8")).hexdigest() != action["preload_sha256"]:
            raise ValueError("Website helper does not match its declared hash")
        script = helper + "\n" + action["run_script"]
    else:
        script = action["run_script"]
    if mode == "download":
        tracks_click = "dbCodeBookMarkDownloadClickRequested();" in script
        script = (
            "let downloadClickRequested = " + ("false" if tracks_click else "true") + ";\n"
            "const dbCodeBookMarkDownloadClickRequested = () => {downloadClickRequested = true;};\n"
            "try {\n"
            "const earlier = page[Symbol.for('dbCodeBook.downloadCapture')];\n"
            "if (earlier && ['waiting','saving'].includes(earlier.state)) throw new Error('Earlier download receiver still pending; observe the original attempt');\n"
            + script + "\n} catch (error) {\n"
            "actionResult = {ok:false, status:downloadClickRequested ? 'DOWNLOAD_SUBMISSION_UNCERTAIN' : 'DOWNLOAD_NOT_CLICKED',\n"
            "click_requested:downloadClickRequested, operation_completed:true, allow_new_export:false,\n"
            "next_action:downloadClickRequested ? 'run_watch_command' : 'fix_cause_then_prepare_new_attempt',\n"
            "attempt_id:" + json.dumps(action["attempt_id"]) + ", message:String(error)};\n}\n"
        )
    return (
        "async (page) => {\n"
        + "const downloadTarget = " + json.dumps(str(download_target.resolve())) + ";\n"
        + ((Path(__file__).with_name('download_capture.js').read_text(encoding='utf-8')
            + "\nconst downloadAttemptId = " + json.dumps(action['attempt_id']) + ";\n") if mode == 'download' else '')
        + "const dbCodeBookAttemptClaimed = " + str(mode == "download").lower() + ";\n"
        + ADAPTER + "\n" + script
        + ("\nif (downloadClickRequested && actionResult && !actionResult.ok) {\n"
           " const observed = await observeDownload(page, downloadAttemptId, 0);\n"
           " actionResult = {...actionResult, ...observed, click_requested:true};\n}\n" if mode == 'download' else '')
        + "\nreturn actionResult;\n}\n"
    )


class Session:
    def __init__(self, name, workdir, code_path, config=None, tab_id=None):
        self.command = playwright_command(config) + ["-s=" + name]
        self.workdir, self.code_path = workdir, code_path
        self.deadline = None
        self.tab_id = tab_id
        self.operation_timeout = 40
        self.retain_receipts = False
        self.receipt_scope = None
        self.last_receipt_id = None
        self.body_check = None
        self.cli_call_timings_ms = []

    def call(self, *args, timeout=None):
        timeout = self.operation_timeout if timeout is None else timeout
        if self.deadline is not None:
            timeout = min(timeout, self.deadline - time.monotonic())
            if timeout <= 0:
                raise TimeoutError("Website phase exceeded its execution limit")
        started = time.monotonic()
        try:
            result = subprocess.run(self.command + list(args), cwd=self.workdir,
                                    capture_output=True, encoding="utf-8", timeout=timeout,
                                    stdin=subprocess.DEVNULL)
        finally:
            self.cli_call_timings_ms.append(round((time.monotonic() - started) * 1000))
        if result.returncode or "### Error" in result.stdout:
            raise RuntimeError(result.stdout + result.stderr)
        return result.stdout

    def code(self, code, *, receipt_id=None, expires_at_ms=None, recovery_url=None):
        previous_deadline = self.deadline
        self.deadline = time.monotonic() + self.operation_timeout
        if previous_deadline is not None:
            self.deadline = min(previous_deadline, self.deadline)
        self.cli_call_timings_ms = []
        try:
            receipt_id = receipt_id or uuid.uuid4().hex
            expires_at_ms = expires_at_ms or int((time.time() + self.operation_timeout) * 1000)
            self.last_receipt_id = receipt_id
            if self.retain_receipts and self.tab_id:
                self.code_path.with_suffix('.receipt.json').write_text(json.dumps({
                    'receipt_id':receipt_id, 'tab_id':self.tab_id, 'scope':self.receipt_scope,
                    'recorded_at':time.time(), 'phase_timeout_seconds':self.operation_timeout,
                    'expires_at_ms':expires_at_ms,
                }, ensure_ascii=False, indent=2), encoding='utf-8')
            with temporary_browser_script(bind_code(code, self.tab_id, receipt_id,
                                                   expires_at_ms,
                                                   self.retain_receipts, self.receipt_scope, recovery_url)) as path:
                output = self.call("--raw", "run-code", "--filename", str(path))
            # The CLI returns early when its selected tab opens a dialog, even if
            # our bound handler dismisses it. Retrieve that same operation only;
            # never replay the click/upload/submit to obtain a result.
            if not output.strip() and self.tab_id:
                recovery = '''async page => {
                  const receipt = page.context()[Symbol.for('dbCodeBook.syncReceipts')]?.get(%s)
                    || page[Symbol.for('dbCodeBook.boundAction')];
                  if (!receipt || receipt.id !== %s) throw new Error('Bound action receipt unavailable; do not replay');
                  return await receipt.operation;
                }''' % (json.dumps(receipt_id), json.dumps(receipt_id))
                with temporary_browser_script(bind_code(recovery, self.tab_id)) as path:
                    output = self.call("--raw", "run-code", "--filename", str(path))
            try:
                return json.loads(output)
            except json.JSONDecodeError as exc:
                raise RuntimeError("CLI did not return JSON: " + output) from exc
        finally:
            self.deadline = previous_deadline

    def upload(self, selector, path):
        # Wait for each asynchronous attachment import before starting the next.
        if not self.tab_id:
            raise ValueError('Upload requires a bound tab')
        if not Path(path).is_file():
            raise FileNotFoundError(path)
        file_path = str(Path(path).resolve())
        attachment = selector == "#documents-sidebar-input"
        read_names = """() => document.querySelector('#documents-sidebar-list').innerText
          .split(/\\r?\\n/).map(line => line.trim())
          .filter(line => /\\.(xlsx|xls|csv|docx?|txt|pdf)$/i.test(line))"""
        wait_code = """await page.waitForFunction(expected => {
            const actual = document.querySelector('#documents-sidebar-list').innerText
              .split(/\\r?\\n/).map(line => line.trim())
              .filter(line => /\\.(xlsx|xls|csv|docx?|txt|pdf)$/i.test(line));
            return JSON.stringify(actual) === JSON.stringify(expected);
          }, expected, {timeout: 60000});
          return {ok:true};
        """
        prefix = ('const expected = await page.evaluate(' + read_names + ');'
                  + ' expected.push(' + json.dumps(Path(path).name) + ');') if attachment else ''
        wait = wait_code if attachment else '''await page.waitForFunction(expected => {const text=document.querySelector('#editor').value; return expected ? text.length===expected.length_utf16 && text.slice(0,160)===expected.head && text.slice(-150)===expected.tail : text.length>0;}, BODY_CHECK, {timeout:30000}); return {ok:true};'''.replace('BODY_CHECK',json.dumps(self.body_check))
        self.code('async page => {' + prefix + ' await page.locator(' + json.dumps(selector)
                  + ').setInputFiles(' + json.dumps(file_path) + ');' + wait + '}')


def run_website_prepare(session, action, output_path):
    """Resume an uncertain preparation receipt instead of replaying navigation."""
    from prepare_website import browser_code
    browser_code(action)  # Validate identity and recovery URL before browser access.
    fingerprint = hashlib.sha256(json.dumps(action, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
    scope = {'kind': 'website-prepare', 'action_sha256': fingerprint}
    receipt_path = session.code_path.with_suffix('.receipt.json')
    prior = json.loads(receipt_path.read_text(encoding='utf-8-sig')) if receipt_path.is_file() else None
    result = json.loads(output_path.read_text(encoding='utf-8-sig')) if output_path.is_file() else {}
    pending = prior and (result.get('receipt_id') != prior.get('receipt_id') or
                         result.get('status') == 'WEBSITE_PREPARE_PENDING')
    if pending and (prior.get('tab_id') != session.tab_id or prior.get('scope') != scope):
        return {'ok': False, 'status': 'WEBSITE_PREPARE_PENDING', 'operation_completed': False,
                'receipt_id': prior['receipt_id'], 'tab_id': prior.get('tab_id'),
                'message': 'Resume the original preparation action and binding before changing inputs.'}
    receipt_id = prior['receipt_id'] if pending else uuid.uuid4().hex
    # Allow binding, initial login, each original navigation and editor loading
    # their separate budgets, plus five seconds for the CLI to return.
    deadline = prior['expires_at_ms'] if pending else int((time.time() + 35) * 1000)
    session.retain_receipts = True
    session.receipt_scope = scope
    session.operation_timeout = 245
    recovery_url = None if action.get('create') else action['base_url'].rstrip('/') + '/nodes/post/' + str(action['post_id']) + '/'
    try:
        payload = session.code(browser_code(action), receipt_id=receipt_id,
                               expires_at_ms=deadline, recovery_url=recovery_url)
        payload['cli_call_timings_ms'] = getattr(session, 'cli_call_timings_ms', [])
        payload.update(receipt_id=receipt_id, operation_completed=True)
        return payload
    except subprocess.TimeoutExpired as exc:
        return {'ok': False, 'status': 'WEBSITE_PREPARE_PENDING', 'receipt_id': receipt_id,
                'tab_id': session.tab_id, 'operation_completed': False,
                'next_action': 'repeat_same_prepare_to_observe', 'error': str(exc)}
    except (RuntimeError, OSError) as exc:
        message = str(exc)
        if any(marker in message for marker in ('Bound action expired before execution',
                                                'Bound tab is closed or unavailable',
                                                'BOUND_ACTION_PENDING:',
                                                'Preparation receipt identity differs')):
            return {'ok': False, 'status': 'WEBSITE_PREPARE_NOT_STARTED',
                    'receipt_id': receipt_id, 'tab_id': session.tab_id,
                    'operation_completed': True, 'error': message}
        # Transport failure is not evidence that the browser operation stopped.
        return {'ok': False, 'status': 'WEBSITE_PREPARE_PENDING', 'receipt_id': receipt_id,
                'tab_id': session.tab_id, 'operation_completed': False,
                'next_action': 'repeat_same_prepare_to_observe', 'error': str(exc)}


def website_verify_ready(arguments):
    """Use the existing publication gate for both verification and action construction."""
    result = subprocess.run(
        [sys.executable, '-X', 'utf8', str(Path(__file__).with_name('check_definition_readability.py')),
         'verify-ready', *arguments], capture_output=True, encoding='utf-8', stdin=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError('verify-ready failed: ' + (result.stderr or result.stdout).strip())
    data = json.loads(result.stdout)
    if not isinstance(data, dict) or data.get('ok') is not True:
        raise ValueError('verify-ready did not return a successful result')
    return data


def run_website_workflow(args, config):
    """Orchestrate the existing website entry points once; preserve every receipt."""
    import execution_report
    from prepare_website import browser_code

    process = Path(args.process_dir)
    output = Path(args.out)
    intent = read_action(Path(args.action))
    browser_code(intent)  # Validate the same action used by the existing entry point.
    create = intent.get('create', False)
    taxonomy = json.loads(args.taxonomy_plan.read_text(encoding='utf-8-sig')) if args.taxonomy_plan else {}
    if create and (not args.website_title or not (args.directory_tag or taxonomy.get('directory_tag'))
                   or not (args.cross_database_topic or taxonomy.get('cross_database_topic'))):
        raise ValueError('New articles require an explicit title and both confirmed taxonomy choices')
    files = {name: process / ('current_website_' + filename + '.json') for name, filename in (
        ('prepare', 'prepare'), ('preflight', 'preflight'), ('preflight_result', 'preflight_result'),
        ('action', 'action'), ('sync_result', 'sync_result'), ('observation', 'observation'))}
    if output.resolve() in {p.resolve() for p in files.values()}:
        raise ValueError('--out must be separate from the current website receipts')
    common = ['--formal-dir', str(args.formal_dir), '--process-dir', str(process), '--topic-id', args.topic_id]
    try:
        readiness = website_verify_ready(common + (['--without-data-attachment'] if args.without_data_attachment else []))
        if not readiness.get('report_sha256') or not isinstance(readiness.get('artifacts'), dict):
            raise ValueError('Current publication permit has no artifact identity')
    except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired, SystemExit) as error:
        failure = {'ok': False, 'status': 'WEBSITE_RUN_STOPPED', 'phase': 'readiness', 'error': str(error)}
        if not output.exists():
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(failure, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        return failure
    choices = {key: str(getattr(args, key) or '') for key in
               ('formal_dir', 'process_dir', 'topic_id', 'topic_name', 'database', 'website_title',
                'directory_tag', 'cross_database_topic', 'session', 'session_workdir', 'tab_id')}
    choices.update(intent=intent, taxonomy=taxonomy, without_data_attachment=args.without_data_attachment,
                   readiness_report_sha256=readiness['report_sha256'], artifacts=readiness['artifacts'])
    fingerprint = hashlib.sha256(json.dumps(choices, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()

    def save(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    def summary(status, phase, **extra):
        value = {'ok': status == 'WEBSITE_RUN_COMPLETED', 'status': status, 'phase': phase,
                 'fingerprint': fingerprint, 'files': {k: str(v) for k, v in files.items()}, **extra}
        save(output, value)
        return value

    def confirmed_result(result, report, stage, statuses=('ARTICLE_PAGE_RETURNED', 'ARTICLE_SAVED_CONFIRMED')):
        status = result.get('status')
        return bool(stage and result.get('ok') is (status != 'SYNC_SAVE_REJECTED') and status in statuses
                    and result.get('sync_run_id') == report.get('run_id')
                    and result.get('sync_attempt') == stage.get('attempt')
                    and result.get('sync_started_at') == stage.get('started_at'))

    def close_result(source=None):
        report_path, markdown_path = execution_report.paths(str(process))
        report = execution_report.load(report_path)
        stages = report.get('stages', [])
        sync_stage = next((s for s in reversed(stages) if s.get('stage_id') == 'website_sync'), None)
        source = source or files['sync_result']
        if not sync_stage or not source.is_file():
            raise ValueError('Original sync result or matching report stage is unavailable')
        result = json.loads(source.read_text(encoding='utf-8-sig'))
        if not confirmed_result(result, report, sync_stage,
                ('ARTICLE_PAGE_RETURNED', 'ARTICLE_SAVED_CONFIRMED', 'SYNC_SAVE_REJECTED')):
            raise ValueError('Original sync result does not confirm this report attempt')
        if result.get('status') == 'SYNC_SAVE_REJECTED':
            if sync_stage.get('status') == 'running':
                finished = execution_report.now().isoformat(timespec='milliseconds')
                sync_stage.update(status='failed', finished_at=finished,
                    elapsed_seconds=execution_report.elapsed_seconds(sync_stage['started_at'], finished),
                    summary=['服务器明确拒绝保存：' + str(result.get('error') or result.get('save_response'))],
                    outputs=[str(source.resolve())], browser_result=result)
                execution_report.save(report_path, markdown_path, report)
            elif sync_stage.get('status') != 'failed':
                raise ValueError('A rejected response cannot replace a completed submission')
            return summary('WEBSITE_RUN_SAVE_REJECTED', 'save_rejected', result=result,
                           next_action='retry_same_workflow')
        if sync_stage.get('status') == 'running' or (
                sync_stage.get('status') == 'failed' and result.get('status') == 'ARTICLE_SAVED_CONFIRMED'):
            execution_report.command_website_finish(argparse.Namespace(process_dir=str(process),
                result=source, result_json=None))
            report = execution_report.load(report_path)
            sync_stage = next(s for s in reversed(report['stages']) if s.get('stage_id') == 'website_sync')
        elif sync_stage.get('status') not in ('completed', 'completed_with_issues'):
            raise ValueError('The matching sync stage has not completed')
        if report.get('status') == 'running':
            status = 'completed_with_issues' if report.get('issues') or sync_stage.get('status') == 'completed_with_issues' else 'completed'
            execution_report.command_finish(argparse.Namespace(process_dir=str(process), status=status,
                summary=['网站已同步，待用户检查。']))
        elif report.get('status') not in ('completed', 'completed_with_issues'):
            raise ValueError('Report is not ready for successful closure')
        return summary('WEBSITE_RUN_COMPLETED', 'complete', sync_result=str(source))

    def observe_original(failed, action, tab_id):
        session = Session(args.session, args.session_workdir, files['observation'].with_suffix('.browser.js'), config, tab_id)
        observed = observe_sync(session, action, failed, wait_ms=60000)
        if observed.get('late_navigation_observed'):
            observed['original_result_path'] = str(files['sync_result'].resolve())
        record_sync_resolution(session, failed, observed)
        save(files['observation'], observed)
        if observed.get('ok') is True and observed.get('status') == 'ARTICLE_PAGE_RETURNED':
            summary('WEBSITE_RUN_IN_PROGRESS', 'closure', tab_id=tab_id)
            return close_result(files['observation'])
        if observed.get('status') == 'SYNC_SAVE_REJECTED':
            return close_result(files['observation'])
        return summary('WEBSITE_RUN_OBSERVATION_REQUIRED', 'sync', result=observed, tab_id=tab_id)

    report_path, _ = execution_report.paths(str(process))
    report = execution_report.load(report_path) if report_path.exists() else {}
    stages = report.get('stages', [])
    running = {s.get('stage_id') for s in stages if s.get('status') == 'running'} if report.get('status') == 'running' else set()
    prior = json.loads(output.read_text(encoding='utf-8-sig')) if output.exists() else None
    same_version = bool(prior and prior.get('fingerprint') == fingerprint)
    resume_preparation = (prior and prior.get('phase') == 'sync' and
                          'website_preparation' in running and not running.intersection({'website_sync', 'website_closure'}))
    if prior and prior.get('status') == 'WEBSITE_RUN_COMPLETED' and prior.get('fingerprint') == fingerprint:
        return prior
    if prior and prior.get('phase') == 'save_rejected' and same_version:
        stage = next((s for s in reversed(stages) if s.get('stage_id') == 'website_sync'), None)
        source = Path(stage['outputs'][0]) if stage and stage.get('outputs') else files['sync_result']
        failed = json.loads(source.read_text(encoding='utf-8-sig')) if source.is_file() else {}
        if stage and stage.get('status') == 'failed' and confirmed_result(failed, report, stage, ('SYNC_SAVE_REJECTED',)):
            binding = failed.get('observation') or failed.get('recovery', {}).get('observation') or {}
            session = Session(args.session, args.session_workdir, files['observation'].with_suffix('.browser.js'), config, binding.get('tab_id'))
            try:
                confirmation_path = process / 'website_sync_result.json'
                confirmed = confirm_saved_sync(session, read_action(files['action']), failed, source, confirmation_path)
            except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired, SystemExit) as error:
                return summary('WEBSITE_RUN_OBSERVATION_REQUIRED', 'save_rejected', error=str(error))
            if confirmed.get('ok') is True and confirmed.get('status') == 'ARTICLE_SAVED_CONFIRMED':
                save(confirmation_path, confirmed)
                summary('WEBSITE_RUN_IN_PROGRESS', 'closure')
                try:
                    return close_result(confirmation_path)
                except (ValueError, OSError, SystemExit) as error:
                    return summary('WEBSITE_RUN_CLOSURE_REQUIRED', 'closure', error=str(error))
    if prior and prior.get('status') != 'WEBSITE_RUN_COMPLETED' and prior.get('phase') in ('sync', 'closure') and not resume_preparation:
        sync_stage = next((s for s in reversed(stages) if s.get('stage_id') == 'website_sync'), None)
        standard_path = process / 'website_sync_result.json'
        standard = json.loads(standard_path.read_text(encoding='utf-8-sig')) if standard_path.is_file() else {}
        standard_matches = (sync_stage and sync_stage.get('status') in ('completed', 'completed_with_issues')
                            and confirmed_result(standard, report, sync_stage))
        closure_source = None
        if same_version and (standard_matches or confirmed_result(standard, report, sync_stage, ('ARTICLE_SAVED_CONFIRMED',))):
            closure_source = standard_path
        elif standard_matches and report.get('status') in ('completed', 'completed_with_issues'):
            prior = {**prior, 'ok':True, 'status':'WEBSITE_RUN_COMPLETED', 'phase':'complete', 'sync_result':str(standard_path)}
            save(output, prior)
        else:
            observed = json.loads(files['observation'].read_text(encoding='utf-8-sig')) if files['observation'].is_file() else {}
            if (confirmed_result(observed, report, sync_stage, ('SYNC_SAVE_REJECTED',))
                    or same_version and confirmed_result(observed, report, sync_stage)):
                closure_source = files['observation']
        saved = {}
        if closure_source is None:
            saved = json.loads(files['sync_result'].read_text(encoding='utf-8-sig')) if files['sync_result'].is_file() else {}
            if (not standard_matches and confirmed_result(saved, report, sync_stage, ('SYNC_SAVE_REJECTED',))
                    or same_version and confirmed_result(saved, report, sync_stage, ('ARTICLE_PAGE_RETURNED',))):
                closure_source = files['sync_result']
        if closure_source is not None:
            try:
                return close_result(closure_source)
            except (ValueError, OSError, SystemExit) as error:
                return summary('WEBSITE_RUN_CLOSURE_REQUIRED', 'closure', error=str(error))
        if (not standard_matches and prior.get('fingerprint') == fingerprint and sync_stage
                and sync_stage.get('status') == 'running' and files['action'].is_file()
                and saved.get('status') in ('SUBMISSION_UNCERTAIN', 'SYNC_FAILED')
                and saved.get('sync_run_id') == report.get('run_id')
                and saved.get('sync_attempt') == sync_stage.get('attempt')
                and saved.get('sync_started_at') == sync_stage.get('started_at')):
            try:
                return observe_original(saved, read_action(files['action']), (saved.get('observation') or {}).get('tab_id'))
            except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired, SystemExit) as error:
                return summary('WEBSITE_RUN_OBSERVATION_REQUIRED', 'sync', error=str(error))
        if not standard_matches or report.get('status') not in ('completed', 'completed_with_issues'):
            return {'ok': False, 'status': 'WEBSITE_RUN_OBSERVATION_REQUIRED', 'phase': prior.get('phase'),
                    'message': 'The current submission must be observed; an older result cannot establish its outcome.',
                    'previous_output': str(output)}
    if running.intersection({'website_sync', 'website_closure'}):
        return {'ok': False, 'status': 'WEBSITE_RUN_OBSERVATION_REQUIRED', 'phase': 'sync',
                'message': 'An existing submission or closure must be observed; do not replay it.',
                'files': {k: str(v) for k, v in files.items()}}
    try:
        summary('WEBSITE_RUN_IN_PROGRESS', 'readiness')
        execution_report.begin_website_preparation(process, args.database, args.topic_id, args.topic_name)
        summary('WEBSITE_RUN_IN_PROGRESS', 'prepare')
        session = Session(args.session, args.session_workdir, files['prepare'].with_suffix('.browser.js'), config, args.tab_id)
        prepared = None
        receipt_path = session.code_path.with_suffix('.receipt.json')
        if (prior and prior.get('phase') in ('readiness', 'prepare', 'preflight', 'sync', 'save_rejected')
                and (prior.get('phase') != 'save_rejected' or same_version)
                and files['prepare'].is_file() and receipt_path.is_file()):
            candidate = json.loads(files['prepare'].read_text(encoding='utf-8-sig'))
            receipt = json.loads(receipt_path.read_text(encoding='utf-8-sig'))
            scope_hash = hashlib.sha256(json.dumps(intent, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
            if (candidate.get('ok') is True and candidate.get('status') == 'WEBSITE_EDITOR_READY'
                    and candidate.get('operation_completed') is True and candidate.get('receipt_id')
                    and candidate.get('receipt_id') == receipt.get('receipt_id')
                    and receipt.get('tab_id') == args.tab_id and candidate.get('tab_id')
                    and receipt.get('scope') == {'kind': 'website-prepare', 'action_sha256': scope_hash}):
                prepared = candidate
        if prepared is None:
            prepared = run_website_prepare(session, intent, files['prepare'])
            save(files['prepare'], prepared)
        if prepared.get('ok') is not True or prepared.get('status') != 'WEBSITE_EDITOR_READY':
            return summary('WEBSITE_RUN_STOPPED', 'prepare', result=prepared)
        tab_id = prepared.get('tab_id')
        if not tab_id:
            raise ValueError('Website preparation did not return the bound tab identity')
        verify_args = common + ['--database', args.database, '--topic-name', args.topic_name,
                                '--base-url', intent['base_url']]
        if create:
            verify_args += ['--create']
        else:
            verify_args += ['--post-id', str(intent['post_id']), '--website-prepare', str(files['prepare'])]
        for name, option in (('website_title', '--website-title'), ('directory_tag', '--directory-tag'),
                             ('cross_database_topic', '--cross-database-topic'), ('taxonomy_plan', '--taxonomy-plan')):
            if getattr(args, name):
                verify_args += [option, str(getattr(args, name))]
        if args.without_data_attachment:
            verify_args.append('--without-data-attachment')
        preflight = website_verify_ready(verify_args)
        save(files['preflight'], preflight)
        summary('WEBSITE_RUN_IN_PROGRESS', 'preflight', tab_id=tab_id)
        session = Session(args.session, args.session_workdir, files['preflight_result'].with_suffix('.browser.js'), config, tab_id)
        session.operation_timeout = 120
        preflight_result = session.code(build_code(read_action(files['preflight']), 'preflight', None, process / 'unused'))
        save(files['preflight_result'], preflight_result)
        if preflight_result.get('ok') is not True or preflight_result.get('status') != 'SYNC_TAB_READY':
            return summary('WEBSITE_RUN_STOPPED', 'preflight', result=preflight_result, tab_id=tab_id)
        if args.taxonomy_plan and json.loads(args.taxonomy_plan.read_text(encoding='utf-8-sig')) != taxonomy:
            raise ValueError('Taxonomy choices changed after preflight')
        summary('WEBSITE_RUN_IN_PROGRESS', 'sync', tab_id=tab_id)
        action = website_verify_ready(verify_args + ['--start-sync'])
        save(files['action'], action)
        session = Session(args.session, args.session_workdir, files['sync_result'].with_suffix('.browser.js'), config, tab_id)
        result = run_sync(session, read_action(files['action']), read_action(files['preflight']))
        save(files['sync_result'], result)
        if result.get('status') == 'SYNC_SAVE_REJECTED':
            return close_result()
        if result.get('ok') is not True or result.get('status') != 'ARTICLE_PAGE_RETURNED':
            if result.get('status') in ('SUBMISSION_UNCERTAIN', 'SYNC_FAILED') and result.get('observation', {}).get('receipt_id'):
                return observe_original(result, read_action(files['action']), result['observation'].get('tab_id'))
            return summary('WEBSITE_RUN_OBSERVATION_REQUIRED', 'sync', result=result, tab_id=tab_id)
        summary('WEBSITE_RUN_IN_PROGRESS', 'closure', tab_id=tab_id)
        return close_result()
    except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired, SystemExit) as error:
        phase = 'unknown'
        if output.exists():
            phase = json.loads(output.read_text(encoding='utf-8-sig')).get('phase', phase)
        status = 'WEBSITE_RUN_OBSERVATION_REQUIRED' if phase == 'sync' else 'WEBSITE_RUN_STOPPED'
        if phase == 'closure':
            status = 'WEBSITE_RUN_CLOSURE_REQUIRED'
        return summary(status, phase, error=str(error))


def validate_sync_files(payload):
    files = [{"path": payload["note"], "sha256": payload.get("note_sha256")},
             *payload["attachments"]]
    if payload.get('navigation_removal'):
        proof = payload['navigation_removal']
        files.append({'path': proof['before'], 'sha256': proof['before_sha256']})
    for item in files:
        expected = item.get("sha256")
        path = Path(item["path"])
        if (not expected or not path.is_file()
                or hashlib.sha256(path.read_bytes()).hexdigest().upper() != expected.upper()):
            raise ValueError("SYNC_INPUT_CHANGED: " + str(path))


def run_sync(session, action, preflight):
    if not session.tab_id:
        raise ValueError('Synchronization requires a bound tab')
    build_code(action, "sync", preflight, Path("unused"))  # Validate the prepared helper hash.
    helper = preflight["preload_script"].split("\nvar dbCodeBookSyncPreflightTab =", 1)[0]
    payload = action["payload"]
    state = {"phase": "prepare"}
    submitted = False
    started = time.monotonic()
    session.deadline = None
    session.retain_receipts = True
    session.body_check = payload.get('body_check')
    session.receipt_scope = {key:payload.get(key) for key in
                             ('sync_run_id','sync_attempt','sync_started_at','preload_sha256')}
    active_step = 'prepare'
    phase_timings = {}
    phase_calls = {}

    def perform(name, operation, timeout=40):
        nonlocal active_step
        active_step = name
        session.receipt_scope['step'] = name
        session.operation_timeout = timeout
        phase_started = time.monotonic()
        session.cli_call_timings_ms = []
        try:
            return operation()
        finally:
            phase_timings[name] = round((time.monotonic() - phase_started) * 1000)
            phase_calls[name] = list(session.cli_call_timings_ms)

    def step():
        script = ("async page => { const downloadTarget = null;\n" + ADAPTER + helper
                  + "\nconst tab = await resolveDbCodeBookTab(" + json.dumps(action["existing_tab_match"]) + ");"
                  + "\nreturn await syncDbCodeBookPost(tab," + json.dumps(payload) + ","
                  + json.dumps(state) + "); }")
        return session.code(script)

    try:
        validate_sync_files(payload)
        state = perform('prepare', step)
        validate_sync_files(payload)
        perform('body_import', lambda: session.upload("#content-import-input", payload["note"]))
        state = perform('body_check', step)
        for index, attachment in enumerate(payload["attachments"][state["keep"]:]):
            validate_sync_files(payload)
            perform('attachment_' + str(index + state['keep'] + 1),
                    lambda: session.upload("#documents-sidebar-input", attachment["path"]), 65)
        validate_sync_files(payload)
        # A timeout does not say whether the save request reached the server.
        submitted = True
        result = perform('submit', step)
    except Exception as exc:
        result = {"ok": False, "status": "SUBMISSION_UNCERTAIN" if submitted else "SYNC_FAILED",
                  "sync_run_id": payload.get("sync_run_id"),
                  "sync_attempt": payload.get("sync_attempt"),
                  "sync_started_at": payload.get("sync_started_at"),
                  "error": str(exc), "phase": state["phase"],
                  "browser_elapsed_ms": round((time.monotonic() - started) * 1000),
                  "recovery_attempted": False, "recovery_confirmed": False,
                  "recovery_scope": "editor_page_only",
                  "editor_page_restored": False,
                  "content_rollback_status": "NOT_VERIFIED"}
        result['preload_sha256'] = payload.get('preload_sha256')
        result['next_action'] = 'sync-observe'
        result['save_check_required_before_retry'] = submitted
    finally:
        session.deadline = None
        session.retain_receipts = False
        session.operation_timeout = 40
    result['phase_timings_ms'] = phase_timings
    result['phase_cli_calls_ms'] = phase_calls
    if not result.get('ok'):
        # Preserve the original operation for observation; never replay a write.
        result['observation'] = {
            'receipt_id':getattr(session, 'last_receipt_id', None),
            'tab_id':getattr(session, 'tab_id', None), 'step':active_step,
            'scope':dict(session.receipt_scope),
        }
    return result


def observe_sync(session, action, failed_result, wait_ms=10000):
    """Read the original operation; never upload, submit, discard, or reload."""
    payload = action['payload']
    observation = failed_result.get('observation') or {}
    keys = ('sync_run_id','sync_attempt','sync_started_at')
    if any(failed_result.get(key) != payload.get(key) for key in keys):
        raise ValueError('Observation does not belong to the prepared synchronization')
    if failed_result.get('status') == 'SYNC_SAVE_REJECTED':
        return {**failed_result, 'read_only':True, 'result_source':'original_save_response'}
    if not observation.get('receipt_id'):
        return {**{key:payload.get(key) for key in keys}, 'ok':False,
                'status':'SYNC_RECEIPT_UNAVAILABLE', 'read_only':True,
                'next_action':'read_only_saved_state_check'}
    if not session.tab_id or observation.get('tab_id') != session.tab_id:
        raise ValueError('Observation requires the original bound tab')
    receipt_id = observation.get('receipt_id')
    if not isinstance(receipt_id,str) or not re.fullmatch('[0-9a-f]{32}',receipt_id):
        raise ValueError('Original operation receipt is missing; do not replay')
    expected_scope = observation['scope']
    expected_scope = dict(expected_scope)
    if any(expected_scope.get(key) != payload.get(key) for key in (*keys,'preload_sha256')):
        raise ValueError('Observation scope does not match the prepared synchronization')
    if not isinstance(wait_ms, int) or wait_ms < 0 or wait_ms > 60000:
        raise ValueError('Observation wait must be between 0 and 60000 milliseconds')
    old_timeout = getattr(session, 'operation_timeout', 40)
    session.operation_timeout = max(old_timeout, (wait_ms + 999) // 1000 + 10)
    try:
        observed = session.code(r'''async page => {
      const receipt = page.context()[Symbol.for('dbCodeBook.syncReceipts')]?.get(RECEIPT);
      if (!receipt) return {state:'unavailable'};
      const expectedScope = SCOPE;
      const target = TARGET;
      const deadline = Date.now() + WAIT_MS;
      if (receipt.tab_id !== TAB || !receipt.scope ||
          Object.keys(receipt.scope).length !== Object.keys(expectedScope).length ||
          !Object.keys(expectedScope).every(key => receipt.scope[key] === expectedScope[key]))
        throw new Error('Original receipt identity does not match');
      let timer;
      if (receipt.state === 'running') {
        try { await Promise.race([receipt.operation.catch(() => {}), new Promise(resolve => {
          timer = setTimeout(resolve, Math.max(0, deadline - Date.now()));
        })]); } finally {clearTimeout(timer);}
      }
      // A response can arrive after the original wait ended. Read only that
      // completed request; retain the timeout and the normal pending guard.
      const editId = target.edit_path?.match(/^\/nodes\/edit\/([1-9][0-9]*)\/$/)?.[1];
      if (expectedScope.step === 'submit' && receipt.state === 'completed' &&
          receipt.submission_requested === true && editId &&
          receipt.result?.status === 'SUBMISSION_UNCERTAIN' && !receipt.result.save_response &&
          ['edit_url_verified','title_verified','body_verified','attachment_order_verified']
            .every(key => receipt.verified?.[key] === true) && typeof page.requests === 'function') {
        const start = Date.parse(receipt.started_at), end = Date.parse(receipt.finished_at);
        const updateUrl = new URL(`/nodes/api/posts/${editId}/update/`, target.origin).href;
        const candidates = (await page.requests()).filter(request => {
          const timing = request.timing();
          return request.method() === 'PUT' && request.url() === updateUrl &&
            Number.isFinite(start) && Number.isFinite(end) && start <= end &&
            timing.startTime >= start && timing.startTime <= end;
        });
        if (candidates.length === 1 && candidates[0].timing().responseEnd >= 0) {
          const request = candidates[0], response = await request.response();
          if (response && response.request() === request &&
              (response.status() >= 400 || (response.status() >= 200 && response.status() < 300))) {
            const save = {url:response.url(), method:request.method(), http_status:response.status(),
              request_timing:request.timing(), observed_at:new Date().toISOString()};
            try {
              const body = await response.json();
              save.status = body.status ?? null; save.message = body.message ?? null;
            } catch (error) { save.body_error = String(error); }
            if (response.status() >= 400) {
              receipt.result = {...receipt.result, ok:false, status:'SYNC_SAVE_REJECTED',
                save_response:save, error:save.message || `HTTP ${save.http_status}`,
                late_save_response_observed:true, next_action:'retry_same_workflow',
                original_timeout_result:receipt.result};
            } else {
              receipt.result = {...receipt.result, save_response:save,
                late_save_response_observed:true};
            }
          }
        }
      }
      let returnedPost=null, returnedUrl=null;
      const save = receipt.result?.save_response;
      const endedWithResponse = receipt.state==='completed' && receipt.result?.status==='SUBMISSION_UNCERTAIN'
        && save?.http_status>=200 && save?.http_status<300 && save?.status!=='error';
      if ((receipt.state==='failed' || endedWithResponse) && receipt.submission_requested===true && expectedScope.step==='submit') {
        const atArticle = url => url.origin === target.origin &&
          /^\/nodes\/post\/(?:local-)?[1-9][0-9]*\/$/.test(url.pathname) &&
          (target.create || url.pathname.replace('/local-','/') === target.path.replace('/local-','/'));
        if (!atArticle(new URL(page.url())) && Date.now() < deadline) {
          try { await page.waitForURL(atArticle, {timeout: Math.max(1, deadline-Date.now()), waitUntil:'commit'}); }
          catch (error) { if (!/timeout|timed out/i.test(String(error))) throw error; }
        }
        returnedUrl=page.url();
        if (atArticle(new URL(returnedUrl)) && Date.now() < deadline) {
          try { await page.locator('#post-data').waitFor({state:'attached', timeout: Math.max(1, deadline-Date.now())}); }
          catch (error) { if (!/timeout|timed out/i.test(String(error))) throw error; }
        }
        const element=await page.locator('#post-data').count();
        if (element) returnedPost=await page.locator('#post-data').evaluate(el=>{
          const p=JSON.parse(el.textContent);return {id:p.id,title:p.title,
            documents:(p.documents || []).filter(d=>(d.displayIn || 'sidebar')==='sidebar').map(d=>d.name)};
        });
      }
      return {state:receipt.state, result:receipt.result, error:receipt.error,
        submission_requested:receipt.submission_requested, url:returnedUrl, returned_post:returnedPost,
        verified:receipt.verified, finished_at:receipt.finished_at};
    }'''.replace('RECEIPT',json.dumps(receipt_id)).replace('TAB',json.dumps(session.tab_id))
            .replace('SCOPE',json.dumps(expected_scope)).replace('WAIT_MS',str(wait_ms))
            .replace('TARGET',json.dumps({'origin': urlsplit(payload['edit_url']).scheme + '://' + urlsplit(payload['edit_url']).netloc,
                                           'edit_path': urlsplit(payload['edit_url']).path,
                                           'path': urlsplit(payload.get('post_url') or '').path,
                                           'create': bool(payload.get('create'))})))
    finally:
        session.operation_timeout = old_timeout
    common = {key:payload.get(key) for key in keys}
    common.update(observation=observation, observed_at=time.time(), read_only=True,
                  original_status=failed_result.get('status'))
    if observed['state'] == 'completed' and observation['step'] == 'submit':
        result = observed.get('result') or {}
        if result.get('status') == 'SYNC_SAVE_REJECTED':
            return {**result, 'recovery':common}
        if result.get('status') == 'ARTICLE_PAGE_RETURNED' and result.get('ok') is True:
            if any(result.get(key) != payload.get(key) for key in keys):
                raise ValueError('Recovered result belongs to another synchronization')
            return {**result, 'recovered_original_result':True, 'recovery':common}
    # The original wait may end before the already-submitted page returns.
    # Apply the normal URL completion condition to that same bound receipt;
    # preserve the failed receipt rather than relabeling it as completed.
    original_result = observed.get('result') or {}
    save_response = original_result.get('save_response') or {}
    ended_with_response = (observed['state']=='completed'
        and original_result.get('status')=='SUBMISSION_UNCERTAIN'
        and 200 <= save_response.get('http_status', 0) < 300
        and save_response.get('status') != 'error'
        and all(original_result.get(key)==payload.get(key) for key in keys))
    if ((observed['state']=='failed' or ended_with_response) and observation['step']=='submit'
            and observed.get('submission_requested') is True
            and all((observed.get('verified') or {}).get(k) is True for k in
                    ('edit_url_verified','title_verified','body_verified','attachment_order_verified'))):
        current=urlsplit(observed.get('url') or ''); expected=urlsplit(payload['edit_url'])
        match=re.fullmatch(r'/nodes/post/(?:local-)?([1-9][0-9]*)/',current.path)
        post=observed.get('returned_post') or {}
        correct_update=payload.get('create') or (
            current.path.replace('/local-','/')==urlsplit(payload.get('post_url','')).path.replace('/local-','/'))
        edit_id = re.fullmatch(r'/nodes/edit/([1-9][0-9]*)/', expected.path)
        allowed_ids = {match[1]} if match else set()
        if not payload.get('create') and edit_id:
            allowed_ids.add(edit_id[1])
        if (current.scheme==expected.scheme and current.netloc==expected.netloc and match
                and str(post.get('id')) in allowed_ids and correct_update
                and post.get('title')==payload.get('desired_title')
                and post.get('documents')==[x['name'] for x in payload['attachments']]):
            validate_sync_files(payload)
            return {**common,'ok':True,'status':'ARTICLE_PAGE_RETURNED',
                'preload_sha256':payload['preload_sha256'],'post_url':observed['url'],
                'browser_elapsed_ms':failed_result['browser_elapsed_ms'],
                'phase_timings_ms':failed_result.get('phase_timings_ms',{}),
                'late_navigation_observed':True,'original_operation_state':observed['state'],
                'save_response':save_response or None,
                'recovered_original_result':False,
                'quality_checks':{**observed['verified'],'article_page_returned':True}}
    status = {'running':'SYNC_ACTION_PENDING','unavailable':'SYNC_RECEIPT_UNAVAILABLE'}
    result = {**common, 'ok':False, 'status':status.get(observed['state'],
              'SYNC_SAVE_CHECK_REQUIRED' if observed.get('submission_requested') or
              (observation['step']=='submit' and observed.get('submission_requested') is None)
              else 'SYNC_NOT_SUBMITTED'), 'operation_state':observed['state'],
              'operation_error':observed.get('error'), 'verified':observed.get('verified'), 'observed_url':observed.get('url')}
    result['next_action'] = {
        'SYNC_ACTION_PENDING':'observe_same_receipt_later',
        'SYNC_RECEIPT_UNAVAILABLE':'read_only_saved_state_check',
        'SYNC_SAVE_CHECK_REQUIRED':'read_only_saved_state_check',
        'SYNC_NOT_SUBMITTED':'prepare_after_original_operation_ended',
    }[result['status']]
    return result


def record_sync_resolution(session, failed_result, result):
    """Record an already verified conclusion without rewriting the original receipt."""
    if failed_result.get('status') == 'SYNC_SAVE_REJECTED':
        return
    if result.get('status') not in {'ARTICLE_PAGE_RETURNED', 'ARTICLE_SAVED_CONFIRMED', 'SYNC_NOT_SUBMITTED'}:
        return
    observation = failed_result.get('observation') or {}
    if not observation.get('receipt_id'):
        return
    evidence = {'receipt_id': observation['receipt_id'], 'tab_id': observation.get('tab_id'),
                'scope': observation.get('scope'), 'status': result['status']}
    try:
        acknowledged = session.code('''async page => {
          const proof = EVIDENCE;
          const receipt = page.context()[Symbol.for('dbCodeBook.syncReceipts')]?.get(proof.receipt_id);
          if (!receipt || receipt.state === 'running' || receipt.tab_id !== proof.tab_id ||
              JSON.stringify(receipt.scope) !== JSON.stringify(proof.scope)) return {recorded:false};
          receipt.resolution = {status:proof.status, recorded_at:new Date().toISOString()};
          return {recorded:true};
        }'''.replace('EVIDENCE', json.dumps(evidence)))
        result['receipt_resolution_recorded'] = acknowledged.get('recorded') is True
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        result['receipt_resolution_recorded'] = False
        result['receipt_resolution_error'] = str(exc)


def saved_note_sections(note):
    """Compare the site's public lazy sections without depending on website code."""
    section_headings = ('定义的组分概览','定义的组分详情')
    sections = {}
    for heading in section_headings:
        candidates = []
        for match in re.finditer(r'^##[ \t]+' + re.escape(heading) + r'[ \t]*$',note,re.M):
            end = re.search(r'^##[ \t]+',note[match.end():],re.M)
            end = match.end()+end.start() if end else len(note)
            candidates.append((end-match.end(),match.start(),match.end(),end))
        if not candidates:
            continue
        _,start,body_start,end=max(candidates)
        part=note[body_start:end].strip()
        opening=re.match(r'^\s*<details\b(?=[^>]*\bcustom-details\b)[^>]*>',part,re.I)
        if opening:
            summary=re.search(r'<summary\b[^>]*>.*?</summary>',part[opening.end():],re.I|re.S)
            if not summary:
                raise ValueError('Lazy section has no summary')
            body=opening.end()+summary.end(); depth=0; close=None
            for tag in re.finditer(r'<\s*(/?)details\b[^>]*>',part,re.I):
                depth += -1 if tag[1] else 1
                if depth==0:
                    close=tag.start();break
            if close is None or close<=body:
                raise ValueError('Lazy section has unbalanced details')
            part=part[body:close].strip()
        sections[heading]=part
        # Preserve heading boundaries. Only section body is replaced in this view.
        note=note[:body_start]+'\n\n__LAZY_SECTION__\n\n'+note[end:]
    return note,sections


def saved_definition_library(note, article_id=None):
    """Normalize only the identified definition-library section, preserving its evidence."""
    headings=list(re.finditer(r'^##[ \t]+定义[ \t]*\n|^<h2\b(?=[^>]*\bdata-definition-library\b)(?=[^>]*\bhidden\b)[^>]*>定义</h2>[ \t]*\n',note,re.M))
    if len(headings)!=1:
        raise ValueError('Saved definition library heading is missing or ambiguous')
    heading=headings[0]
    following=re.search(r'^##[ \t]+',note[heading.end():],re.M)
    end=heading.end()+following.start() if following else len(note)
    body=note[heading.end():end].strip()
    styles=lambda text: set(re.findall(r'<style\b[^>]*>.*?</style>',text,re.I|re.S))
    if heading.group().startswith('<h2'):
        placeholder=re.match(r'^<details\b(?=[^>]*\bdata-definition-library\b)(?=[^>]*\bhidden\b)(?=[^>]*\bdata-component-details-url="[^"]*/definitions/")[^>]*>.*?</details>',body,re.S)
        if not placeholder:
            raise ValueError('Saved definition library placeholder differs')
        opening=re.match(r'^<details\b[^>]*>',placeholder[0])
        path=re.search(r'data-component-details-url="([^"]+)"',opening[0])[1]
        if article_id is not None and path!=f'/nodes/api/posts/{article_id}/component-section/definitions/':
            raise ValueError('Saved definition library placeholder identity differs')
        inner=placeholder[0][opening.end():-len('</details>')].strip()
        canonical=re.sub(r'>\s+<','><',inner)
        expected_placeholder=('<summary data-toggle-summary><span class="icon">+</span><span class="text">'
            '<span class="open-text">点击收起详情</span><span class="close-text">点击查看详情</span>'
            '</span></summary><div class="lazy-component-details-status">点击后加载这一部分。</div>'
            '<div class="lazy-component-details-body" hidden></div>')
        if canonical!=expected_placeholder:
            raise ValueError('Saved definition library placeholder content differs')
        remainder=body[placeholder.end():].strip()
        if re.sub(r'<style\b[^>]*>.*?</style>','',remainder,flags=re.I|re.S).strip():
            raise ValueError('Saved definition library has unexpected content')
        definition=None
        style_set=styles(remainder)
    else:
        definition=body
        style_set=styles(body)
    normalized=note[:heading.start()]+'## 定义\n\n__DEFINITION_LIBRARY__\n\n'+note[end:]
    return normalized,definition,style_set


def confirm_saved_sync(session, action, failed_result, original_result_path, out):
    """Confirm an ended uncertain submission through normal read-only page controls."""
    observed=observe_sync(session,action,failed_result)
    payload=action['payload']
    rejected = observed.get('status') == 'SYNC_SAVE_REJECTED' and not payload.get('create')
    observation = failed_result.get('observation') or failed_result.get('recovery', {}).get('observation') or {}
    if rejected:
        if not session.tab_id or observation.get('tab_id') != session.tab_id:
            raise ValueError('Saved confirmation requires the original bound tab')
        current = urlsplit(session.code('async page => ({url: page.url()})')['url'])
        expected = urlsplit(payload['post_url'])
        if (current.scheme, current.netloc, current.path.replace('/local-', '/').rstrip('/')) != (
                expected.scheme, expected.netloc, expected.path.replace('/local-', '/').rstrip('/')):
            return observed
    elif observed.get('status')!='SYNC_SAVE_CHECK_REQUIRED':
        return observed
    if not rejected and not all((observed.get('verified') or {}).get(k) is True for k in
               ('edit_url_verified','title_verified','body_verified','attachment_order_verified')):
        raise ValueError('Original submission has no complete pre-submit checks')
    validate_sync_files(payload)
    started=datetime.now(timezone.utc).isoformat(timespec='milliseconds')
    evidence_path=out.with_suffix('.saved-page.json')
    download_targets=[{'name':item['name'],'path':str(out.with_suffix(f'.attachment-{index+1}.xlsx').resolve())}
                      for index,item in enumerate(payload['attachments'])]
    code=r"""async boundPage => {
      const payload=PAYLOAD;
      const target=payload.confirm_current_page || payload.create ? boundPage.url() : payload.post_url;
      const targetUrl=new URL(target), expected=new URL(payload.post_url || payload.edit_url);
      if (targetUrl.origin!==expected.origin || !/^\/nodes\/post\/(?:local-)?[1-9][0-9]*\/$/.test(targetUrl.pathname))
        throw new Error('No confirmed article URL is available; keep the original page');
      const publicSelector='details[data-component-details-url]:not([data-definition-library])';
      // Always isolate confirmation controls from the user's original page.
      const reuseBoundPage=false;
      const page=await boundPage.context().newPage();
function savedLazyCapture(page, article, preparedInternalId=null) {
  const target = new URL(article);
  const publicId = target.pathname.match(/^\/nodes\/post\/(?:local-)?([1-9][0-9]*)\/$/)?.[1];
  if (!publicId) throw new Error('No confirmed article URL');
  const id = preparedInternalId === null ? publicId : String(preparedInternalId);
  if (!/^[1-9][0-9]*$/.test(id)) throw new Error('Invalid prepared internal article ID');
  const records = new Map();
  const accepts = value => {
    const url = new URL(value, target);
    return url.origin === target.origin &&
      new RegExp('^/nodes/api/posts/' + id + '/component-section/[A-Za-z0-9_-]+/$').test(url.pathname);
  };
  const listener = response => {
    if (!accepts(response.url())) return;
    const url = new URL(response.url());
    const record = {url: url.href, httpStatus: response.status(), ready: false};
    const list = records.get(url.pathname) || [];
    list.push(record); records.set(url.pathname, list);
    // Consume both success and error immediately: no orphan rejected promises.
    record.pending = (async () => {
      try {
        if (!response.ok()) throw new Error('HTTP ' + response.status());
        if (response.request().method() !== 'GET') throw new Error('Unexpected response method');
        const part = await response.json();
        if (part.status !== 'success' || typeof part.markdown !== 'string')
          throw new Error('Invalid lazy response status/markdown');
        record.markdown = part.markdown;
      } catch (error) { record.error = String(error); }
      finally { record.ready = true; }
    })();
  };
  page.on('response', listener);
  return {records, target, accepts, dispose: () => page.off('response', listener)};
}

async function readSavedLazy(page, node, index, capture, allowedPaths, deadline) {
  let path, state;
  const snapshot = () => node.evaluate(el => ({open: el.open,
    initialized: el.dataset.lazyInitialized, loaded: el.dataset.loaded, loading: el.dataset.loading}));
  const error = reason => new Error(JSON.stringify({reason, index, article: page.url(), path,
    ...(state || {}), responses: (capture.records.get(path) || []).map(r =>
      ({url:r.url, httpStatus:r.httpStatus, ready:r.ready, error:r.error}))}));
  try {
    path = await node.getAttribute('data-component-details-url');
    if (!path || !capture.accepts(path)) throw error('Invalid section origin/post/path');
    const url = new URL(path, capture.target);
    if (!allowedPaths.includes(url.pathname)) throw error('Undeclared section path');
    path = url.pathname;
    const tick = async () => {
      if (Date.now() >= deadline) throw error('Lazy section deadline exceeded');
      await page.waitForTimeout(Math.min(25, Math.max(1,deadline-Date.now())));
    };
    while ((state = await snapshot()).initialized !== 'true') await tick();
    let responses = capture.records.get(path) || [];
    if (!responses.length && state.loaded !== 'true' && state.loading !== 'true') {
      // A natively open but idle node may have opened before listener setup.
      // Use only normal temporary-page UI to close/reopen it; never mutate flags.
      if (state.open) {
        await node.locator(':scope > summary').click({timeout:Math.max(1,deadline-Date.now()),noWaitAfter:true});
        state = await snapshot();
        if (state.open) throw error('Idle section failed to close');
      }
      if (state.loaded !== 'true' && state.loading !== 'true')
        await node.locator(':scope > summary').click({timeout:Math.max(1,deadline-Date.now()),noWaitAfter:true});
    }
    while (true) {
      state = await snapshot(); responses = capture.records.get(path) || [];
      if (responses.length > 1) throw error('Ambiguous repeated section responses');
      if (responses.length === 1 && responses[0].ready) {
        if (responses[0].error) throw error(responses[0].error);
        return {url:path, markdown:responses[0].markdown};
      }
      if (state.loaded === 'true' && !responses.length) throw error('Loaded section lacks captured UI response');
      await tick();
    }
  } catch (cause) {
    // Best effort snapshot is diagnostic only, never evidence of saved markdown.
    try { state = await snapshot(); } catch (_) {}
    throw error(String(cause));
  }
}
      // Install before navigation so an early/loading/loaded UI response is retained.
      const preparedEditor = payload.create ? null : new URL(payload.edit_url).pathname.match(/^\/nodes\/edit\/([1-9][0-9]*)\/$/);
      if (!payload.create && !preparedEditor) throw new Error('Missing prepared editor identity');
      const capture=savedLazyCapture(page,target,payload.create ? null : preparedEditor[1]);
      const lazyDeadline=Date.now()+45000;
      try {
      await page.bringToFront(); // Activate only the temporary read-only page.
      await page.goto(target,{waitUntil:'commit',timeout:20000});
      const current=new URL(page.url());
      if (current.origin!==expected.origin || !/^\/nodes\/post\/(?:local-)?[1-9][0-9]*\/$/.test(current.pathname))
        throw new Error('Read-only confirmation is not on a task article');
      if (!payload.create && current.pathname.replace('/local-','/')!==new URL(payload.post_url).pathname.replace('/local-','/'))
        throw new Error('Read-only confirmation article identity mismatch');
      const post=JSON.parse(await page.locator('#post-data').textContent({timeout:15000}));
      if (post.title!==payload.desired_title) throw new Error('Saved title differs');
      const hasPreparedIdentity=!payload.create &&
        typeof payload.identity_title_exact==='string' && payload.identity_title_exact.trim() &&
        typeof payload.identity_category==='string' && payload.identity_category.trim();
      const expectedCategory=hasPreparedIdentity ? payload.identity_category : payload.database_category;
      if (typeof post.category!=='string' || typeof expectedCategory!=='string' ||
          post.category.toLowerCase()!==expectedCategory.toLowerCase()) throw new Error('Saved database differs');
      if (!payload.create) {
        const editId=new URL(payload.edit_url).pathname.match(/^\/nodes\/edit\/([1-9][0-9]*)\/$/);
        if (!editId || String(post.id)!==editId[1]) throw new Error('Saved article identity differs');
      }
      const documents=(post.documents || []).filter(d=>(d.displayIn || 'sidebar')==='sidebar');
      if (JSON.stringify(documents.map(d=>d.name))!==JSON.stringify(payload.attachments.map(d=>d.name)))
        throw new Error('Saved attachment order differs');
      const sections=[];
      const publicSections=(post.lazy_component_sections || []).filter(key=>key!=='definitions');
      if (publicSections.length)
        await page.waitForFunction(n => document.querySelectorAll('details[data-component-details-url]:not([data-definition-library])').length === n,
          publicSections.length, {timeout:15000});
      const nodes=page.locator(publicSelector);
      const allowedPaths=publicSections.map(key=>`/nodes/api/posts/${post.id}/component-section/${key}/`);
      if (await nodes.count()!==allowedPaths.length) throw new Error('Saved lazy section count differs');
      const seenPaths=new Set();
      for(let i=0;i<await nodes.count();i++) {
        const section=await readSavedLazy(page,nodes.nth(i),i,capture,allowedPaths,lazyDeadline);
        if (seenPaths.has(section.url)) throw new Error('Duplicate saved lazy section path');
        seenPaths.add(section.url); sections.push(section);
      }
      const articleUrl=page.url();
      const downloadPage=await page.context().newPage();
      try {
        for(let i=0;i<documents.length;i++) {
          const target=payload.confirmation_downloads[i];
          const {url:ref,name}=documents[i];
          if (typeof ref!=='string' || name!==target.name)
            throw new Error('Saved attachment link differs');
          let fileUrl;
          // Current posts expose a document reference scoped to the internal post ID.
          if (/^[0-9a-f]{64}$/.test(ref) && /^[1-9][0-9]*$/.test(String(post.id))) {
            fileUrl=new URL('/nodes/api/posts/'+post.id+'/documents/download/',articleUrl);
            fileUrl.searchParams.set('url',ref);
          } else {
            // Older sites expose the file URL directly.
            if (!/^(?:\/|media\/|https?:\/\/)/i.test(ref)) throw new Error('Saved attachment link differs');
            fileUrl=new URL(ref,articleUrl);
            if (fileUrl.origin!==current.origin) throw new Error('Saved attachment link differs');
          }
          const downloadPromise=downloadPage.waitForEvent('download',{timeout:30000});
          downloadPromise.catch(()=>{});
          let response;
          try { response=await downloadPage.goto(fileUrl.href,{waitUntil:'commit',timeout:30000}); }
          catch(error) { if (!/net::ERR_ABORTED/.test(String(error))) throw error; }
          if (response) throw new Error('Expected attachment download for '+name+', received HTTP '+response.status());
          const download=await downloadPromise;
          await download.saveAs(target.path);
          if (await download.failure()) throw new Error('Saved attachment download failed');
        }
      } finally { await downloadPage.close({runBeforeUnload:false}); }
      let definitionLibrary;
      if (post.lazy_component_sections?.includes('definitions')) {
        const link=page.getByRole('link',{name:'查看全部定义',exact:true});
        const href=await link.getAttribute('href');
        const definitionsUrl=new URL(href,articleUrl), articleIdentity=new URL(articleUrl);
        const id=articleIdentity.pathname.match(/^\/nodes\/post\/(?:local-)?([1-9][0-9]*)\/$/);
        if (!href || definitionsUrl.origin!==articleIdentity.origin ||
            definitionsUrl.pathname.replace('/local-','/')!==`/nodes/post/${id?.[1]}/definitions/` ||
            href!==post.definitions_url) throw new Error('Saved definition library link differs');
        const definitionsPage=reuseBoundPage ? await page.context().newPage() : page;
        try {
          await definitionsPage.goto(definitionsUrl.href,{waitUntil:'commit',timeout:20000});
          const loadedUrl=new URL(definitionsPage.url());
          if (loadedUrl.origin!==definitionsUrl.origin || loadedUrl.pathname.replace('/local-','/')!==definitionsUrl.pathname.replace('/local-','/'))
            throw new Error('Saved definition library URL differs');
          const library=JSON.parse(await definitionsPage.locator('#post-data').textContent({timeout:15000}));
          const publicUrl=new URL(library.public_url,articleUrl);
          if (String(library.id)!==String(post.id) || library.title!==post.title || library.category!==post.category ||
              library.definitions_page!==true || publicUrl.origin!==articleIdentity.origin ||
              publicUrl.pathname.replace('/local-','/')!==articleIdentity.pathname.replace('/local-','/'))
            throw new Error('Saved definition library identity differs');
          definitionLibrary={url:definitionsPage.url(),id:library.id,category:library.category,title:library.title,
            definitions_page:library.definitions_page,public_url:library.public_url,content:library.content};
        } finally { if (reuseBoundPage) await definitionsPage.close({runBeforeUnload:false}); }
      }
      return {url:articleUrl,id:post.id,category:post.category,title:post.title,content:post.content,documents,sections,
        ...(definitionLibrary ? {definition_library:definitionLibrary} : {})};
      } finally { capture.dispose(); await page.close({runBeforeUnload:false}); }
    }""".replace('PAYLOAD',json.dumps({
        **{k:payload.get(k) for k in ('create','post_url','edit_url','desired_title','attachments','database_category',
                                    'identity_title_exact','identity_category')},
        'confirm_current_page':rejected,
        'confirmation_downloads':download_targets},ensure_ascii=False))
    previous_timeout=session.operation_timeout;session.operation_timeout=120
    try:
        saved=session.code(code)
    finally:
        session.operation_timeout=previous_timeout
    evidence_path.write_text(json.dumps(saved,ensure_ascii=False,indent=2),encoding='utf-8')
    expected=Path(payload['note']).read_text(encoding='utf-8-sig').strip()
    actual_content=saved['content'].strip()
    if saved.get('definition_library'):
        expected,definition,expected_styles=saved_definition_library(expected)
        actual_content,placeholder,actual_styles=saved_definition_library(actual_content,saved['id'])
        if definition is None or placeholder is not None or expected_styles!=actual_styles:
            raise ValueError('Saved definition library styles or placement differ')
        library=saved['definition_library']
        wrapper=re.fullmatch(r'\s*<a href="([^"]+)">返回笔记</a>\s*##[ \t]+全部定义[ \t]*\n(.*)',library['content'],re.S)
        if not wrapper:
            raise ValueError('Saved definition library page differs')
        back=urlsplit(urljoin(saved['url'],wrapper[1])); article=urlsplit(saved['url'])
        if (back.scheme,back.netloc,back.path.replace('/local-','/'))!=(article.scheme,article.netloc,article.path.replace('/local-','/')):
            raise ValueError('Saved definition library return link differs')
        if wrapper[2].strip()!=definition:
            raise ValueError('Saved definition library content differs')
    expected_outside,expected_sections=saved_note_sections(expected)
    styles=lambda text: {style for style in re.findall(r'<style\b[^>]*>.*?</style>',text,re.I|re.S) if '.custom-details' in style}
    if styles(expected)!=styles(actual_content):
        raise ValueError('Saved component styles differ')
    actual_outside,actual_sections=saved_note_sections(actual_content)
    if expected_outside!=actual_outside or set(expected_sections)!=set(actual_sections):
        raise ValueError('Saved article content differs outside lazy sections')
    for heading,key in (('定义的组分概览','overview'),('定义的组分详情','details')):
        if heading not in expected_sections:
            continue
        candidates=[s for s in saved['sections'] if s['url'].rstrip('/').endswith('/'+key)]
        if candidates:
            if len(candidates)!=1 or candidates[0]['markdown']!=expected_sections[heading]:
                raise ValueError('Saved lazy section differs: '+heading)
        elif actual_sections[heading]!=expected_sections[heading]:
            raise ValueError('Saved component section differs: '+heading)
    attachment_checks=[]
    for item,target in zip(payload['attachments'],download_targets):
        downloaded=Path(target['path'])
        if not downloaded.is_file() or hashlib.sha256(downloaded.read_bytes()).hexdigest().upper()!=item['sha256'].upper():
            raise ValueError('Saved attachment bytes differ: '+item['name'])
        attachment_checks.append({'name':item['name'],'sha256':item['sha256']})
    validate_sync_files(payload)
    for target in download_targets:
        Path(target['path']).unlink()
    return {'ok':True,'status':'ARTICLE_SAVED_CONFIRMED',
        **{key:payload.get(key) for key in ('sync_run_id','sync_attempt','sync_started_at','preload_sha256')},
        'post_url':saved['url'],'confirmation_started_at':started,
        'confirmation_finished_at':datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
        'original_result_path':str(original_result_path.resolve()),
        'original_browser_elapsed_ms':failed_result['browser_elapsed_ms'],
        'read_only':True,'saved_content_verified':True,'saved_attachment_hashes_verified':True,
        'observation':observation, 'evidence_path':str(evidence_path.resolve()),
        'quality_checks':{k:True for k in ('edit_url_verified','title_verified','body_verified',
                         'attachment_order_verified','article_page_returned')},
        'attachment_signatures':attachment_checks}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--action", type=Path)
    actions.add_argument("--action-json", help="source-read: inline action JSON without an action file")
    parser.add_argument("--mode", choices=["bind", "tab-code", "source-read", "website-prepare", "website-run", "taxonomy-options", "login-status", "login-open", "select", "download", "download-observe", "preflight", "sync", "sync-observe", "sync-confirm"], required=True)
    parser.add_argument("--database", choices=['charls', 'elsa', 'hrs', 'share', 'chns', 'knhanes', 'klosa', 'mhas', 'nhanes', 'nhanesiii', 'nhis'])
    parser.add_argument('--dataset-id')
    parser.add_argument("--script", type=Path, help="tab-code: async page function restricted to the bound page")
    parser.add_argument("--tab-index", type=int, help="Observed tab-list index; only used to create a binding")
    parser.add_argument("--tab-id", help="Stable Chromium target id from mode bind; never an index")
    parser.add_argument("--preflight", type=Path)
    parser.add_argument("--result", type=Path, help="sync-observe: original unmodified failure result")
    parser.add_argument("--resume", type=Path, help="source-read: reuse completed receipts from an earlier identical request")
    parser.add_argument("--session", required=True)
    parser.add_argument("--session-workdir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument('--formal-dir', type=Path)
    parser.add_argument('--process-dir', type=Path)
    parser.add_argument('--topic-id')
    parser.add_argument('--topic-name')
    parser.add_argument('--website-title')
    parser.add_argument('--directory-tag')
    parser.add_argument('--cross-database-topic')
    parser.add_argument('--taxonomy-plan', type=Path)
    parser.add_argument('--without-data-attachment', action='store_true')
    parser.add_argument('--language', choices=['en', 'ko'])
    args = parser.parse_args()
    if args.action_json is not None and args.mode != 'source-read':
        parser.error('--action-json is only supported for source-read')
    config = load_config(args.config)
    command = playwright_command(config)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.mode == 'website-run':
        if not all((args.action, args.tab_id, args.database, args.formal_dir, args.process_dir,
                    args.topic_id, args.topic_name)):
            parser.error('website-run requires --action, --tab-id, --database, --formal-dir, --process-dir, --topic-id and --topic-name')
        try:
            payload = run_website_workflow(args, config)
        except (ValueError, OSError, json.JSONDecodeError, SystemExit) as error:
            payload = {'ok': False, 'status': 'WEBSITE_RUN_STOPPED', 'error': str(error)}
        print(json.dumps(payload, ensure_ascii=False))
        raise SystemExit(0 if payload.get('ok') else 1)
    if args.mode == 'download-observe':
        if not args.tab_id or not args.action:
            parser.error('download-observe requires the original --action and --tab-id')
        action = read_action(args.action)
        helper = Path(__file__).with_name('download_capture.js').read_text(encoding='utf-8')
        code = 'async page => {\n' + helper + '\nreturn observeDownload(page, ' + json.dumps(action['attempt_id']) + ');}'
        try:
            payload = Session(args.session, args.session_workdir,
                              args.out.with_suffix('.browser.js'), config, args.tab_id).code(code)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            payload = {'ok': False, 'status': 'DOWNLOAD_RECEIVER_UNAVAILABLE',
                       'allow_new_export': False, 'next_action': 'run_watch_command', 'error': str(exc)}
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(payload, ensure_ascii=False))
        raise SystemExit(0 if payload.get('ok') else 1)
    if args.mode == "website-prepare":
        if not args.tab_id or not args.action:
            parser.error('website-prepare requires --tab-id and --action')
        try:
            payload = run_website_prepare(
                Session(args.session, args.session_workdir,
                        args.out.with_suffix('.browser.js'), config, args.tab_id),
                read_action(args.action), args.out)
        except ValueError as exc:
            parser.error(str(exc))
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(payload, ensure_ascii=False))
        raise SystemExit(0 if payload.get('ok') else 1)
    if args.mode == "source-read":
        from source_read import run_read
        if not args.tab_id or not args.database or (args.action is None and args.action_json is None):
            parser.error('source-read requires --tab-id, --database and --action-json or --action')
        try:
            action = json.loads(args.action_json) if args.action_json is not None else read_action(args.action)
            if not isinstance(action, dict):
                raise ValueError('source-read action must be a JSON object')
            if args.database == "klosa":
                from klosa_adapter_contract import require_context
                require_context(action, args.language)
            payload = run_read(
                Session(args.session, args.session_workdir, args.out.with_suffix('.browser.js'), config, args.tab_id),
                action, database_url(config, args.database, args.language, args.dataset_id), args.database, args.out, args.resume)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps({"ok": payload["ok"], "status": payload["status"],
                          "receipt": str(args.out.resolve()),
                          "completed_count": len(payload["completed"]),
                          "remaining_periods": payload["remaining_periods"],
                          "pending": payload["pending"], "failed": payload["failed"]}, ensure_ascii=False))
        raise SystemExit(0 if payload.get('ok') else 1)
    if args.mode in {"login-status", "login-open", "select"}:
        from prepare_source_selection import browser_code
        if not args.tab_id or not args.database:
            parser.error('login/selection requires --tab-id and --database')
        action = read_action(args.action) if args.action else {}
        url = database_url(config, args.database, args.language, args.dataset_id)
        if args.database == "klosa" and args.mode == "select":
            from klosa_adapter_contract import require_context
            require_context(action, args.language, url)
        if args.database == 'nhis' and args.mode == 'select':
            from nhis_export_contract import require_context
            require_context(action, args.dataset_id)
        if args.mode == 'select':
            if action.get('url') != url:
                parser.error('selection action must match the configured database URL')
        else:
            action = {'url': url}
        code = browser_code(action, args.mode)
        try:
            payload = Session(args.session, args.session_workdir,
                              args.out.with_suffix('.browser.js'), config, args.tab_id).code(code)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            payload = {'ok': False, 'status': 'SESSION_UNAVAILABLE_OR_UNCERTAIN', 'error': str(exc)}
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(payload, ensure_ascii=False))
        raise SystemExit(0 if payload.get('ok') else 1)
    if args.mode == "taxonomy-options":
        if not args.tab_id:
            parser.error('taxonomy-options requires --tab-id')
        helper = Path(__file__).with_name('website_taxonomy.js').read_text(encoding='utf-8')
        payload = Session(args.session, args.session_workdir,
                          args.out.with_suffix('.browser.js'), config, args.tab_id).code(
                              'async page => {\n' + helper + '\nreturn {ok:true, url:page.url(), fields:await readWebsiteTaxonomy({playwright:page})}; }')
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(payload, ensure_ascii=False))
        return
    if args.mode == "tab-code":
        if not args.tab_id or not args.script:
            parser.error('tab-code requires --tab-id and --script')
        payload = Session(args.session, args.session_workdir,
                          args.out.with_suffix('.browser.js'), config, args.tab_id).code(
                              args.script.read_text(encoding='utf-8-sig'))
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(payload, ensure_ascii=False))
        return
    if args.mode == "bind":
        if args.tab_index is None or args.tab_index < 0:
            parser.error('bind requires a nonnegative --tab-index from tab-list')
        session = Session(args.session, args.session_workdir, args.out.with_suffix('.browser.js'), config)
        payload = session.code('''async page => {
          const selected = page.context().pages()[%d];
          if (!selected) throw new Error('Observed tab index no longer exists');
          const cdp=await page.context().newCDPSession(selected);
          try { const result=await cdp.send('Target.getTargetInfo');
            selected[Symbol.for('dbCodeBook.targetId')]=result.targetInfo.targetId;
            const key=Symbol.for('dbCodeBook.boundTargets');
            const targets=page.context()[key] || (page.context()[key]=new Map());
            targets.set(result.targetInfo.targetId,selected);
            return {ok:true,tab_id:result.targetInfo.targetId,url:selected.url()}; }
          finally {await cdp.detach();}
        }''' % args.tab_index)
        payload.update(session=args.session, session_workdir=str(args.session_workdir.resolve()))
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(payload, ensure_ascii=False))
        return
    if not args.action:
        parser.error('--action is required for browser actions')
    action = read_action(args.action)
    if args.mode == "download" and action.get("database") == "klosa":
        from klosa_adapter_contract import require_context
        require_context(action, args.language, database_url(config, "klosa", args.language))
    if args.mode == 'download' and action.get('database') == 'nhis':
        from nhis_export_contract import require_context
        require_context(action, args.dataset_id)
        if action.get('existing_tab_path') != database_url(config, 'nhis', dataset_id=args.dataset_id):
            parser.error('NHIS download action differs from the configured dataset URL')
    preflight = read_action(args.preflight) if args.preflight else None
    target = args.out.parent / ("download-" + action.get("attempt_id", "unused") + ".zip")
    if args.mode in {'sync-observe','sync-confirm'}:
        if not args.result or not args.tab_id:
            parser.error('sync-observe requires --result and the original --tab-id')
        if args.result.resolve() == args.out.resolve():
            parser.error('Keep the original failure result; use a separate --out')
        session = Session(args.session, args.session_workdir, args.out.with_suffix('.browser.js'), config, args.tab_id)
        try:
            if args.mode == 'sync-confirm':
                payload = confirm_saved_sync(session, action, read_action(args.result),args.result,args.out)
            else:
                payload = observe_sync(session, action, read_action(args.result))
                if payload.get("late_navigation_observed"):
                    payload["original_result_path"] = str(args.result.resolve())
            record_sync_resolution(session, read_action(args.result), payload)
        except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            payload = {'ok':False, 'status':'SYNC_CONFIRMATION_INCOMPLETE',
                       'error':str(exc), 'read_only':True, 'allow_resubmit':False,
                       'next_action':'resolve_the_reported_evidence_gap',
                       'original_result_path':str(args.result.resolve())}
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2),encoding='utf-8')
        print(json.dumps(payload, ensure_ascii=False))
        raise SystemExit(0 if payload.get('ok') else 1)
    if args.mode == "sync":
        if not args.tab_id:
            parser.error('sync requires --tab-id')
        payload = run_sync(Session(args.session, args.session_workdir, args.out.with_suffix(".browser.js"), config, args.tab_id),
                           action, preflight)
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False))
        raise SystemExit(0 if payload.get("ok") else 1)
    code = bind_code(build_code(action, args.mode, preflight, target), args.tab_id)
    if args.mode == "download":
        # Claim locally before dispatch: a timeout must never cause a second paid click.
        attempt_file = Path(action["attempt_file"])
        with attempt_file.open("x", encoding="utf-8") as handle:
            json.dump({"attempt_id": action["attempt_id"], "session": args.session,
                       "status": "claimed_before_cli_dispatch"}, handle)
    try:
        with temporary_browser_script(code) as code_path:
            result = subprocess.run(
                command + ["-s=" + args.session, "--raw", "run-code", "--filename", str(code_path)],
                cwd=args.session_workdir, encoding="utf-8", capture_output=True,
                timeout=action.get("timeout_ms", 90000) / 1000 + 30, stdin=subprocess.DEVNULL,
            )
        payload = cli_action_result(result)
    except (subprocess.TimeoutExpired, OSError) as exc:
        payload = {"ok": False, "status": "CLI_ACTION_UNCERTAIN",
                   "allow_new_export": False, "message": str(exc)}
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    if not payload.get("ok"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
