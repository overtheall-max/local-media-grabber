"""Bounded, cancelable microphone recognition session."""
import base64
import copy
from collections import deque
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import threading
import uuid
from .media import MediaError
from .text_normalization import normalize_transcript

class Dictation:
    def __init__(self, audio):
        self.audio=audio;self.lock=threading.RLock();self.process=None;self.thread=None
        self.closed_sessions=deque(maxlen=128)
        self.queue=queue.Queue();self.state={'active':False,'busy':False,'ready':False,'status':'未开始','segments':[],'pending_seconds':0,'error':None,'session_id':None}

    def snapshot(self):
        with self.lock:return copy.deepcopy(self.state)

    def start(self, model, language='zh', prompt='', output='simplified', session_id=None):
        with self.lock:
            session_id=session_id or uuid.uuid4().hex
            if session_id in self.closed_sessions:raise MediaError('ERR_SESSION','这次听写启动已取消或结束，请重新开始。')
            if self.state['busy']:raise MediaError('ERR_BUSY','请先停止当前听写。')
            info=self.audio.model_info(model)
            if not info['recognition_available']:raise MediaError('ERR_MODEL','请选择已安装的语音识别模型。')
            config=self.audio.config()
            python=config.get('asr_python') or config.get('audio_python','')
            if not python or not Path(python).is_file():raise MediaError('ERR_MODEL','请配置现有 MLX Audio Python 环境。')
            if output not in [item['value'] for item in info.get('recognition_outputs', [{'value':v,'languages':[language]} for v in ('original','simplified','traditional')]) if language in item['languages']]:raise MediaError('ERR_LANGUAGE','所选模型与输入语种不支持这种输出；请选择原语种转写或模型支持的翻译。')
            if language not in info.get('recognition_languages',['','zh','en']):raise MediaError('ERR_LANGUAGE','所选模型不支持该输入语种，请切换语种或模型。')
            request={'model':model,'language':language,'prompt':prompt,
                     'engine':info.get('recognition_engine','whisper'),
                     'task':'translate' if output=='translate_en' else 'transcribe',
                     'resources':config.get('asr_models',''),
                     **(self.audio.recognition_resources() if hasattr(self.audio,'recognition_resources') else {})}
            self.queue=queue.Queue();self.abort_event=threading.Event()
            self.state.update(session_id=session_id,active=True,busy=True,ready=False,status='正在加载识别模型',segments=[],pending_seconds=0,error=None,model=model,warning='',uncertain=0,vocabulary_note='')
            self.thread=threading.Thread(target=self.run,args=(python,request,output),daemon=True);self.thread.start()
            return self.snapshot()

    def remember_closed(self, session_id):
        if session_id and session_id not in self.closed_sessions:self.closed_sessions.append(session_id)

    def check_session(self, session_id):
        if session_id is not None and session_id != self.state['session_id']:
            raise MediaError('ERR_SESSION', '听写会话已改变；旧请求未作用于当前会话。')

    def submit(self, pcm, source='microphone', ending='stop', pause_before=0, session_id=None):
        if ending not in ('limit','silence','stop'):raise MediaError('ERR_AUDIO','无效的音频边界。')
        if not isinstance(pause_before,(int,float)) or not 0<=pause_before<=3600:raise MediaError('ERR_AUDIO','无效的停顿时长。')
        if source not in ('microphone','system'):raise MediaError('ERR_AUDIO','无效的声音来源。')
        try:raw=base64.b64decode(pcm,validate=True)
        except Exception:raise MediaError('ERR_AUDIO','无效的录音分片。')
        if len(raw)%2 or not 1600<=len(raw)<=320000:raise MediaError('ERR_AUDIO','录音分片需要为 0.05–10 秒、16 kHz 单声道 PCM。')
        duration=len(raw)/32000
        with self.lock:
            self.check_session(session_id)
            if not self.state['active'] or not self.state['ready']:raise MediaError('ERR_BUSY','听写尚未就绪或已停止。')
            if self.state['pending_seconds']+duration>40:raise MediaError('ERR_QUEUE','识别尚未跟上，正在等待队列；当前分片未提交。')
            item={'id':uuid.uuid4().hex,'pcm':pcm,'duration':duration,'source':source,'ending':ending,'pause_before':pause_before}
            self.state['pending_seconds']+=duration;self.queue.put(item)
            return {'id':item['id']}

    def event(self, process):
        for line in process.stdout:
            if not line.startswith('DICTATION_EVENT='):continue
            event=json.loads(line.removeprefix('DICTATION_EVENT='))
            if event['type']=='error':raise MediaError('ERR_ASR','语音识别失败：'+event['message'])
            return event
        raise MediaError('ERR_ASR','识别进程已停止，请检查模型与运行环境。')

    @staticmethod
    def kill_worker(process):
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            # Cancellation and finalization can race on an exiting process group.
            # Reap first; if the child is still alive, target that owned child.
            if process.poll() is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass

    def run(self, python, request, output):
        # Selection and resources belong to this start, even if settings are edited later.
        language=request['language'];process=None
        try:
            env={k:v for k,v in os.environ.items() if k not in ('PYTHONHOME','PYTHONPATH')}
            with self.lock:
                if self.abort_event.is_set():return
                process=subprocess.Popen([python,'-I','-u',str(Path(__file__).with_name('dictation_worker.py'))],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,env=env,start_new_session=True)
                self.process=process
            process.stdin.write(json.dumps(request)+'\n');process.stdin.flush()
            event=self.event(process)
            if event['type']!='ready':raise MediaError('ERR_ASR','模型未能就绪。')
            with self.lock:
                if self.abort_event.is_set():return
                self.state.update(ready=True,status='可以开始收音',load_seconds=event['load_seconds'],vocabulary_note=event.get('vocabulary_note',''))
            while not self.abort_event.is_set():
                try:item=self.queue.get(timeout=.2)
                except queue.Empty:
                    if not self.state['active']:break
                    if process.poll() is not None:raise MediaError('ERR_ASR','识别进程意外退出；已有文字保留，请重新开始。')
                    continue
                with self.lock:self.state['status']='正在识别'
                process.stdin.write(json.dumps(item)+'\n');process.stdin.flush();event=self.event(process)
                if event['type']!='text' or event['id']!=item['id']:raise MediaError('ERR_ASR','识别片段顺序异常。')
                detected='en' if output=='translate_en' else language or event.get('language','')
                event['text']=normalize_transcript(event['text'], 'zh' if detected=='yue' else detected, output)
                with self.lock:
                    if self.abort_event.is_set():break
                    segment={'id':event.get('segment_id',item['id']),'revision':item['id'],
                        'text':event['text'],'seconds':event['seconds'],'source':item['source'],
                        'final':event.get('final',True),'ending':event.get('ending',item['ending']),
                        'pause_before':event.get('pause_before',item['pause_before']),'warning':event.get('warning','')}
                    existing=next((i for i,s in enumerate(self.state['segments']) if s['id']==segment['id']),None)
                    if existing is None:
                        if segment['text'] or segment['warning']:self.state['segments'].append(segment)
                    else:
                        if not segment['text']:
                            # A later empty decode must not erase a previously heard phrase.
                            segment['text']=self.state['segments'][existing]['text']
                            segment['warning']=self.state['segments'][existing].get('warning','')
                        self.state['segments'][existing]=segment
                    warnings=[s['warning'] for s in self.state['segments'] if s.get('warning')]
                    self.state['warning']=warnings[-1] if warnings else ''
                    self.state['uncertain']=len(warnings)
                    self.state['pending_seconds']=max(0,self.state['pending_seconds']-item['duration'])
                    self.state['status']=('正在听写' if event['text'] else '暂未识别到文字，继续聆听') if self.state['active'] else '正在收尾'
        except Exception as exc:
            with self.lock:
                if not self.abort_event.is_set():self.state['error']=str(exc) if isinstance(exc,MediaError) else '识别进程失败；已有文字保留，可停止后保存。'
        finally:
            if process and process.poll() is None:
                self.kill_worker(process)
                process.wait()
            if process:
                for stream in (process.stdin,process.stdout,process.stderr):
                    if stream:
                        try:stream.close()
                        except OSError:pass
            with self.lock:
                self.remember_closed(self.state['session_id'])
                self.process=None;self.queue=queue.Queue();self.state.update(active=False,busy=False,ready=False,pending_seconds=0)
                self.state['status']='识别失败' if self.state['error'] else '已取消' if self.abort_event.is_set() else '已停止'

    def stop(self, abort=False, session_id=None):
        with self.lock:
            if abort and session_id is not None:
                # A cancellation may reach the server before its matching start.
                self.remember_closed(session_id)
                if session_id != self.state['session_id']:
                    return {'session_id':session_id,'cancelled':True,'current_session_unchanged':True}
            self.check_session(session_id)
            self.state['active']=False
            if abort and self.state['busy']:
                self.abort_event.set();self.queue=queue.Queue();self.state['status']='正在取消'
                if self.process and self.process.poll() is None:
                    self.kill_worker(self.process)
            return self.snapshot()

    def close(self):
        self.stop(True)
        if self.thread:self.thread.join(timeout=5)
