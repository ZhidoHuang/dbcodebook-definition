const assert=require('node:assert/strict');
const fs=require('node:fs');
const source=fs.readFileSync(process.argv[2],'utf8');
const body=source.slice(source.indexOf('function savedLazyCapture('),source.indexOf('      // Install before navigation'));
const {savedLazyCapture,readSavedLazy}=new Function(body+'; return {savedLazyCapture,readSavedLazy};')();
const article='https://example.test/nodes/post/local-630/';
const path='/nodes/api/posts/630/component-section/overview/';
function scenario({loaded=false,loading=false,open=false,initialized=true,onTick,onClick}={}) {
 const state={open, dataset:{loaded:String(loaded),loading:String(loading),lazyInitialized:String(initialized)}};
 const handlers=new Set();let clicks=0,ticks=0;
 const page={url:()=>article,on:(_,fn)=>handlers.add(fn),off:(_,fn)=>handlers.delete(fn),
  waitForTimeout:async()=>{ticks++;if(onTick)await onTick(api,ticks);await new Promise(r=>setTimeout(r,1));}};
 const node={evaluate:async f=>f(state),getAttribute:async()=>path,
  locator:()=>({click:async()=>{clicks++;state.open=!state.open;if(onClick)await onClick(api);}})};
 const capture=savedLazyCapture(page,article);
 const emit=({url='https://example.test'+path,ok=true,status='success',markdown='真实UI markdown'}={})=>{
  for(const handler of handlers)handler({url:()=>url,status:()=>ok?200:500,ok:()=>ok,
   request:()=>({method:()=> 'GET'}),json:async()=>({status,markdown})});};
 const api={page,node,capture,state,emit,clicks:()=>clicks,handlers};return api;
}
async function run(s){return readSavedLazy(s.page,s.node,0,s.capture,[path],Date.now()+80);}
(async()=>{
 let s=scenario({onClick:async s=>{s.state.dataset.loaded='true';s.emit();}});
 assert.equal((await run(s)).markdown,'真实UI markdown');assert.equal(s.clicks(),1);
 s=scenario({loading:true,open:true,onTick:async(s,n)=>{if(n===1){s.emit();s.state.dataset.loaded='true';}}});
 assert.equal((await run(s)).markdown,'真实UI markdown');assert.equal(s.clicks(),0);
 s=scenario({loaded:true,open:true});s.emit();assert.equal((await run(s)).markdown,'真实UI markdown');assert.equal(s.clicks(),0);
 s=scenario({initialized:false,onTick:async(s,n)=>{if(n===1)s.state.dataset.lazyInitialized='true';},onClick:async s=>s.emit()});
 assert.equal((await run(s)).markdown,'真实UI markdown');assert.equal(s.clicks(),1);
 s=scenario({loaded:true});await assert.rejects(run(s),/lacks captured UI response/);
 for(const status of ['error',undefined]){
  s=scenario({loaded:true});s.emit(status?{status}:{markdown:42});await assert.rejects(run(s),/Invalid lazy response/);
 }
 s=scenario({loaded:true});s.emit({ok:false});await assert.rejects(run(s),/HTTP 500/);
 for(const url of ['https://other.test'+path,'https://example.test/nodes/api/posts/631/component-section/overview/',
  'https://example.test/nodes/api/posts/630/component-section/details/']) {
  s=scenario({loaded:true});s.emit({url});await assert.rejects(run(s),/lacks captured UI response/);
 }
 s=scenario({open:true,onClick:async s=>{if(s.state.open)s.emit();}});await run(s);assert.equal(s.clicks(),2);
 s=scenario({initialized:false});await assert.rejects(run(s),/deadline/);assert.equal(s.clicks(),0);
 s=scenario({loading:true});await assert.rejects(run(s),/deadline/);assert.equal(s.clicks(),0);
 s=scenario({loaded:true});s.emit();s.emit();await assert.rejects(run(s),/Ambiguous/);
 s.capture.dispose();assert.equal(s.handlers.size,0);
 console.log('LAZY_CANDIDATE_FIXTURE_PASS: 15 bounded scenarios; pure Node pseudo-page only');
})().catch(e=>{console.error(e);process.exitCode=1;});
