// Exercise the actual UI handlers with deterministic native audio callbacks.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const nodes=new Map();
const $=id=>{if(!nodes.has(id))nodes.set(id,{value:'',textContent:'',disabled:false,replaceChildren(...options){this.options=options;this.value=options[0]?.value||'';}});return nodes.get(id);};
$('dictation-input').value='all';$('dictation-model').value='/model';$('dictation-language').value='zh';$('dictation-output').value='traditional';$('dictation-vocabulary').value='信号.txt';
let session,backendSession=null,backendCounter=0,active=false,segments=[],tail=true,stateFailures=0,cancelFailures=0,stateGate=null,chunkGate=null,startGate=null;const calls=[],windowEvents={};
function packet(source,count,level=1000){const bytes=Buffer.alloc(count*2);for(let i=0;i<count;i++)bytes.writeInt16LE(level,i*2);context.window.dictationInput({session,source,pcm:bytes.toString('base64')});}
const context=vm.createContext({$,window:{webkit:{messageHandlers:{native:{}}},addEventListener(name,callback){windowEvents[name]=callback;}},document:{querySelectorAll:()=>[]},Option:function(label,value){this.text=label;this.value=value;},crypto:require('node:crypto').webcrypto,AbortController,Uint8Array,DataView,Math,Map,Set,Promise,Object,String,JSON,atob,btoa,setTimeout,clearTimeout,setInterval:()=>1,clearInterval(){},notice:(message,error)=>{if(error)throw new Error(message);},native:async(action,path)=>{
 if(action==='audioInputStart'){session=JSON.parse(path).session;return ['ok'];}
 if(action==='audioInputStop'){if(tail)packet('system',3200);return ['ok'];}
},audioMetadata:async()=>({models:[]}),api:async(path,body,signal,keepalive)=>{
 const response={session_id:backendSession,active,busy:active,ready:active,status:'ready',segments,pending_seconds:0};
 calls.push({path,body,keepalive});if(path.endsWith('/chunk')&&chunkGate)await chunkGate;
 if(path.endsWith('/state')){if(stateGate)await stateGate;if(stateFailures>0){stateFailures--;throw new Error('temporary connection failure');}}
 if(path.endsWith('/start')){assert(body.session_id);active=true;backendSession=body.session_id;const id=backendSession;if(startGate)await startGate;return {session_id:id};}
 if(path.endsWith('/stop')){assert.equal(body.session_id,backendSession);active=false;}
 if(path.endsWith('/cancel')){assert(body.session_id);if(cancelFailures>0){cancelFailures--;throw new Error('cancel response lost');}if(body.session_id===backendSession)active=false;}
 if(path.endsWith('/chunk'))assert(body.session_id);
 if(path.endsWith('/state'))return response;
 if(path.endsWith('/vocabulary'))return {root:'/words',files:[]};
 return {};
}});
vm.runInContext(fs.readFileSync('src/media_grabber/static/dictation.js','utf8'),context);
(async()=>{
 await $('dictation-start').onclick();
 assert.equal(calls.find(c=>c.path.endsWith('/start')).body.output,'traditional');
 assert.equal(calls.find(c=>c.path.endsWith('/start')).body.vocabulary,'信号.txt');
 packet('system',6400);packet('microphone',6400);
 await $('dictation-stop').onclick();
 // An in-flight chunk submission can finish on the next microtask.
 await new Promise(resolve=>setImmediate(resolve));
 const chunks=calls.filter(c=>c.path.endsWith('/chunk'));
 assert.equal(chunks.length,2);
 const bySource=Object.fromEntries(chunks.map(c=>[c.body.source,Buffer.from(c.body.pcm,'base64').length]));
 assert.deepEqual(bySource,{system:19200,microphone:12800}); // includes final native tail
 assert(calls.findLastIndex(c=>c.path.endsWith('/stop'))>calls.findLastIndex(c=>c.path.endsWith('/chunk')));
 assert.equal($('dictation-level').textContent,'音频输入已关闭');
 const before=calls.length;packet('microphone',128000);assert.equal(calls.length,before); // late callbacks ignored
 segments=[{id:'1',source:'system',text:'连续的半'},{id:'2',source:'system',text:'句话。'},{id:'3',source:'system',text:''},{id:'4',source:'microphone',text:'Hello'},{id:'5',source:'microphone',text:'world.'}];
 await vm.runInContext('pollDictation()',context);
 assert.equal($('dictation-text').value,'【系统】连续的半句话。\n\n【麦克风】Hello world.');
 await vm.runInContext('pollDictation()',context);
 assert.equal($('dictation-text').value,'【系统】连续的半句话。\n\n【麦克风】Hello world.');
 segments=[{id:'1',revision:'1',source:'system',text:'还没说完',final:false}];
 await vm.runInContext('pollDictation()',context);
 segments=[{id:'1',revision:'2',source:'system',text:'还没说完，现在说完了。',final:true},{id:'2',source:'system',text:'另一个段落。',pause_before:2}];
 await vm.runInContext('pollDictation()',context);
 assert.equal($('dictation-text').value,'【系统】还没说完，现在说完了。\n\n另一个段落。');
 segments[1].warning='low confidence';await vm.runInContext('pollDictation()',context);assert($('dictation-text').value.includes('〔待核对〕另一个段落。'));
 $('dictation-text').value+=' 手动笔记';segments=[];
 await $('dictation-start').onclick();
 segments=[{id:'6',source:'microphone',text:'新一轮。'}];
 await vm.runInContext('pollDictation()',context);
 assert($('dictation-text').value.endsWith('手动笔记\n\n【麦克风】新一轮。'));
 await $('dictation-stop').onclick();$('dictation-clear').onclick();assert.equal($('dictation-text').value,'');
 tail=false;segments=[];await $('dictation-start').onclick();
 const marker=calls.length;packet('system',128000,10); // very soft speech survives the former .003 cutoff
 await new Promise(resolve=>setImmediate(resolve));await $('dictation-stop').onclick();
 await new Promise(resolve=>setImmediate(resolve));
 const finalChunks=calls.slice(marker).filter(c=>c.path.endsWith('/chunk'));
 assert.equal(finalChunks.length,2);assert.equal(finalChunks[0].body.ending,'limit');assert.equal(finalChunks[1].body.ending,'stop');
 assert.equal(Buffer.from(finalChunks[1].body.pcm,'base64').length,1600); // empty native tail still finalizes text
 $('dictation-language').options=[{value:''},{value:'zh'},{value:'en'},{value:'yue'}];
 context.window.setDictationModels([{path:'/whisper',name:'Whisper',recognition_available:true},{path:'/qwen',name:'Qwen',chunk_seconds:2,recognition_available:true,recognition_default:true,supports_vocabulary:true,recognition_languages:['','zh','en','yue']},{path:'/zip',name:'Zipformer',chunk_seconds:.5,recognition_available:true,supports_vocabulary:true,recognition_languages:['','zh']}]);
 assert.equal($('dictation-model').value,'/qwen');assert(!$('dictation-vocabulary-tools').hidden);
 $('dictation-language').value='en';$('dictation-model').value='/zip';$('dictation-model').onchange();
 assert.equal($('dictation-language').value,'zh');assert(!$('dictation-language').options.some(o=>o.value==='en'));
 $('dictation-model').value='/qwen';$('dictation-model').onchange();$('dictation-language').value='en';$('dictation-language').onchange();
 assert.equal($('dictation-output').options.length,1);assert.equal($('dictation-output').options[0].text,'英语原文');
 $('dictation-language').value='';$('dictation-language').onchange();assert.equal($('dictation-output').options[0].text,'原语种（自动识别）');
 // Short transport windows must not turn three pending packets into an early stop.
 $('dictation-model').value='/zip';$('dictation-language').value='zh';
 await $('dictation-start').onclick();
 let releaseChunks;chunkGate=new Promise(resolve=>releaseChunks=resolve);
 const queueMarker=calls.length;
 for(let i=0;i<4;i++)packet('system',8000);
 assert.equal(vm.runInContext('micActive',context),true);
 assert(!calls.slice(queueMarker).some(c=>c.path.endsWith('/stop')));
 releaseChunks();chunkGate=null;await new Promise(resolve=>setImmediate(resolve));
 // One failed state read keeps recording; simultaneous polls share one request.
 stateFailures=1;await vm.runInContext('pollDictation()',context);
 assert.equal(vm.runInContext('micActive',context),true);assert(active);
 let releaseState;stateGate=new Promise(resolve=>releaseState=resolve);
 const stateMarker=calls.length;
 const polls=[vm.runInContext('pollDictation()',context),vm.runInContext('pollDictation()',context)];
 assert.equal(calls.slice(stateMarker).filter(c=>c.path.endsWith('/state')).length,1);
 releaseState();stateGate=null;await Promise.all(polls);
 // Sustained disconnection closes native input AND cancels the backend.
 stateFailures=3;
 for(let i=0;i<3;i++)await vm.runInContext('pollDictation()',context);
 assert.equal(vm.runInContext('micActive',context),false);assert(!active);
 await vm.runInContext('pollDictation()',context);
 assert.equal(context.window.dictationBusy,false);
 // Cancel is not ignored while graceful stop waits on an in-flight upload.
 segments=[];await $('dictation-start').onclick();
 chunkGate=new Promise(resolve=>releaseChunks=resolve);
 packet('system',8000);
 const graceful=$('dictation-stop').onclick();
 await new Promise(resolve=>setImmediate(resolve));
 const cancelled=$('dictation-cancel').onclick();
 await new Promise(resolve=>setImmediate(resolve));assert(!active);
 releaseChunks();chunkGate=null;await Promise.all([graceful,cancelled]);
 await new Promise(resolve=>setImmediate(resolve));
 // A cancelled upload may finish after a fresh session has queued its own audio.
 segments=[];await $('dictation-start').onclick();
 let finishOld;chunkGate=new Promise(resolve=>finishOld=resolve);
 packet('system',8000);const oldSession=backendSession;
 await $('dictation-cancel').onclick();assert(!active);
 chunkGate=null;await $('dictation-start').onclick();assert.notEqual(backendSession,oldSession);
 let finishNew;chunkGate=new Promise(resolve=>finishNew=resolve);
 packet('system',8000);packet('system',8000);
 assert.equal(vm.runInContext('micPending.length',context),2);
 finishOld();await new Promise(resolve=>setImmediate(resolve));
 assert.equal(vm.runInContext('micPending.length',context),2);
 assert(vm.runInContext('micSending',context));assert(active);
 finishNew();chunkGate=null;await new Promise(resolve=>setImmediate(resolve));
 assert.equal(vm.runInContext('micPending.length',context),0);
 await $('dictation-cancel').onclick();
 // Failure of an old upload cannot shut down the next session's native input.
 segments=[];await $('dictation-start').onclick();
 let failOld;chunkGate=new Promise((resolve,reject)=>failOld=reject);
 packet('system',8000);await $('dictation-cancel').onclick();chunkGate=null;
 await $('dictation-start').onclick();failOld(new Error('old upload failed'));
 await new Promise(resolve=>setImmediate(resolve));
 assert(active);assert(vm.runInContext('micActive',context));
 await $('dictation-cancel').onclick();
 // A delayed status read from the old generation cannot replace new-session text.
 segments=[{id:'old',source:'system',text:'old status'}];
 let finishOldState;stateGate=new Promise(resolve=>finishOldState=resolve);
 const oldPoll=vm.runInContext('pollDictation()',context);stateGate=null;segments=[];
 await $('dictation-start').onclick();
 segments=[{id:'new',source:'system',text:'new status'}];await vm.runInContext('pollDictation()',context);
 const newText=$('dictation-text').value;finishOldState();await oldPoll;
 assert.equal($('dictation-text').value,newText);assert(active);assert(vm.runInContext('micActive',context));
 await $('dictation-cancel').onclick();
 // Cancelling before start returns must cancel the ID returned by that start.
 let finishStart;startGate=new Promise(resolve=>finishStart=resolve);
 const pendingStart=$('dictation-start').onclick();await new Promise(resolve=>setImmediate(resolve));
 await $('dictation-cancel').onclick();assert.equal(context.window.dictationBusy,false);
 finishStart();startGate=null;await pendingStart;
 assert(!active);assert.equal(context.window.dictationBusy,false);
 // A start accepted by the server can lose its response; cancellation still knows its ID.
 let failStart;startGate=new Promise((resolve,reject)=>failStart=reject);
 const lostStart=$('dictation-start').onclick();await new Promise(resolve=>setImmediate(resolve));
 const lostSession=backendSession;failStart(new Error('start response lost'));startGate=null;
 await assert.rejects(lostStart,/start response lost/);
 assert(!active);assert.equal(context.window.dictationBusy,false);
 assert(calls.some(c=>c.path.endsWith('/cancel')&&c.body.session_id===lostSession));
 // If both start response and cancellation fail, keep the same ID and stop controls until confirmed.
 startGate=new Promise((resolve,reject)=>failStart=reject);
 const uncertainStart=$('dictation-start').onclick();await new Promise(resolve=>setImmediate(resolve));
 const uncertainSession=backendSession;cancelFailures=3;failStart(new Error('start and cancel transport failure'));startGate=null;
 await assert.rejects(uncertainStart,/start and cancel transport failure/);
 assert(active);assert(context.window.dictationBusy);assert.equal($('dictation-cancel').disabled,false);
 assert.notEqual(vm.runInContext('micTimer',context),null);assert.equal(vm.runInContext('backendSession',context),uncertainSession);
 cancelFailures=0;await vm.runInContext('pollDictation()',context);await vm.runInContext('pollDictation()',context);
 assert(!active);assert.equal(context.window.dictationBusy,false);assert.equal(vm.runInContext('backendSession',context),uncertainSession);
 // Unloading during the pending start sends a session-bound keepalive cancellation.
 startGate=new Promise(resolve=>finishStart=resolve);
 const unloadingStart=$('dictation-start').onclick();await new Promise(resolve=>setImmediate(resolve));
 const unloadingSession=backendSession;windowEvents.pagehide();await new Promise(resolve=>setImmediate(resolve));
 assert(!active);assert(calls.some(c=>c.path.endsWith('/cancel')&&c.body.session_id===unloadingSession&&c.keepalive));
 finishStart();startGate=null;await unloadingStart;assert(!vm.runInContext('micActive',context));
 // A late start response only cancels its own session, leaving a newer recording alone.
 startGate=new Promise(resolve=>finishStart=resolve);
 const lateStart=$('dictation-start').onclick();await new Promise(resolve=>setImmediate(resolve));
 const lateSession=backendSession;await $('dictation-cancel').onclick();startGate=null;
 await $('dictation-start').onclick();const currentSession=backendSession;assert.notEqual(currentSession,lateSession);
 finishStart();await lateStart;assert(active);assert.equal(backendSession,currentSession);assert(vm.runInContext('micActive',context));
 await $('dictation-cancel').onclick();
 console.log('PASS: session-bound requests, late uploads/status/start, lost start response and unload during startup');
 segments=[];await $('dictation-start').onclick();
 windowEvents.pagehide();await new Promise(resolve=>setImmediate(resolve));
 assert(!active);assert(calls.some(c=>c.path.endsWith('/cancel')));
 await vm.runInContext('pollDictation()',context);
 console.log('PASS: page unload cancels the backend');
 console.log('PASS: transport duration budget, serialized polling, transient recovery, backend cancellation');
 console.log('PASS: default Qwen, engine-dependent languages and TXT vocabulary');
 console.log('PASS: separate sources, native tail drain, backend stop ordering, late callbacks');
 console.log('PASS: continuous paragraphs, source changes, duplicate polls, editable text and new sessions');
})().catch(e=>{console.error(e);process.exitCode=1;});
