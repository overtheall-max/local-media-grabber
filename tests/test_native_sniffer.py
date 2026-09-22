import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from media_grabber.native_sniffer import NativeSniffer
from media_grabber.security import NetworkPolicy
from media_grabber.app import create_app
from media_grabber.core import Manager, TERMINAL
from media_grabber.engine import Engine
from media_grabber.media import MediaError, probe
from test_sniffer import wait_for


def test_native_capture_scoping_and_download(tmp_path,media_server):
    origin,_=media_server
    s=NativeSniffer(NetworkPolicy(frozenset({origin})))
    m=Manager(tmp_path,Engine(s.policy))
    try:
        s.start()
        entry={'url':origin+'/sample.mp4','mime':'video/mp4','title':'Native browser media','duration':2,'referer':origin+'/watch'}
        state=s.analyze([entry,entry,{'url':'file:///private/key','mime':'video/mp4'},{'url':origin+'/chunk.m4s','mime':'video/mp4'}],
            [{'name':'s','value':'sensitive','domain':'127.0.0.1','path':'/','secure':False},
             {'name':'wrong','value':'foreign-secret','domain':'elsewhere.example','path':'/'}],'fixture')
        assert len(state['candidates'])==1
        assert 'sensitive' not in json.dumps(state)
        candidate=s.candidate(state['candidates'][0]['id'])
        assert len(candidate['context']['cookies'])==1
        assert candidate['context']['duration']==2
        for mode in ['video','audio']:
            t=m.submit(candidate['url'],candidate['context'])
            t=wait_for(lambda:m.get(t['id']),lambda t:t['status'] in TERMINAL|{'READY'})
            assert t['status']=='READY',t
            m.start(t['id'],['observed'],mode=mode)
            t=wait_for(lambda:m.get(t['id']),lambda t:t['status'] in TERMINAL)
            assert t['status']=='COMPLETED',t
            result=probe(Path(t['result']['path']),{mode})
            assert abs(result['duration']-2)<.2
        assert 'sensitive' not in json.dumps(m.store.db.execute('SELECT snapshot,source FROM downloads').fetchall())
        s.close()
        assert s.snapshot()['candidates']==[]
        with pytest.raises(MediaError):s.candidate(state['candidates'][0]['id'])
    finally:s.close();m.close()


def test_native_api_auth_and_validation(tmp_path):
    m=Manager(tmp_path)
    with TestClient(create_app(m,'http://testserver','test-native')) as c:
        assert c.post('/api/sniff/native/start').status_code==401
        auth={'Authorization':'Bearer test-native','Origin':'http://testserver','X-CSRF-Token':'test-native'}
        assert c.post('/api/sniff/native/start',headers={**auth,'Origin':'https://bad.example'}).status_code==403
        assert c.post('/api/sniff/native/start',json={},headers=auth).status_code==200
        assert c.post('/api/sniff/native/analyze',json={'entries':[],'cookies':[]},headers=auth).status_code==200
        invalid={'entries':[{'url':'https://example.org/a.mp4','duration':-2}],'cookies':[]}
        assert c.post('/api/sniff/native/analyze',json=invalid,headers=auth).status_code==422
        assert c.post('/api/sniff/stop',json={},headers=auth).status_code==200


def test_observer_keeps_fetch_semantics_and_scopes_redirect_headers():
    import subprocess
    script=Path(__file__).parents[1]/'desktop/MediaObserver.js'
    harness=r'''
const vm=require('node:vm'),fs=require('node:fs');
const events=[];
const context={URL,Headers,Request,Number,Map,WeakMap,JSON,
 location:new URL('https://source.example/watch?private=fixture'),
 document:{title:'fixture',referrerPolicy:'',querySelectorAll:()=>[],addEventListener:()=>{}},
 performance:{getEntriesByType:()=>[]},setInterval:()=>{},
 XMLHttpRequest:class{open(){} send(){} setRequestHeader(){}},
};
context.window=context;
context.webkit={messageHandlers:{mediaObserved:{postMessage:x=>events.push(x)}}};
context.fetch=async url=>({ok:!url.includes('opaque'),url:url.includes('opaque')?'':url.includes('redirect')?'https://other.example/a.mp4':url,headers:new Headers({'content-type':'video/mp4'})});
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),context);
(async()=>{
 const headers={authorization:'fixture-secret'};
 await context.fetch('https://source.example/a.mp4',{headers});
 await context.fetch('https://source.example/redirect',{headers});
 const opaque=await context.fetch('https://source.example/opaque',{headers});
 if(opaque.ok!==false||events.length!==2)throw Error('fetch semantics changed');
 if(events[0].headers.authorization!=='fixture-secret')throw Error('same-origin credentials lost');
 if(events[1].headers.authorization||events[1].referer!=='https://source.example/')throw Error('cross-origin credential leak');
 console.log('OBSERVER_SCOPE_PASS');
})().catch(e=>{console.error(e.message);process.exit(1)});
'''
    result=subprocess.run(['node','-e',harness,str(script)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    assert 'OBSERVER_SCOPE_PASS' in result.stdout
