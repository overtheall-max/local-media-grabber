"""Conservative local VAD; preserve the original utterance for recognition.

VAD is rerun over the bounded growing utterance, so a weak onset can be
reconsidered with subsequent context. No word blacklist or confidence deletion.
"""
import numpy as np

class SpeechActivity:
    def __init__(self, path):
        import onnxruntime as ort
        ort.disable_telemetry_events()
        options=ort.SessionOptions();options.intra_op_num_threads=1;options.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(path),sess_options=options,providers=['CPUExecutionProvider'])

    def inspect(self, audio):
        if not len(audio) or not np.any(audio):return None
        # VAD alone gets gain compensation. Recognition always gets original PCM.
        peak=float(np.max(np.abs(audio)))
        gain=min(100., .15/max(peak,1e-9)) if peak<.15 else 1.
        samples=audio*gain
        h=np.zeros((2,1,64),np.float32);c=h.copy();probabilities=[]
        for offset in range(0,len(samples),512):
            x=np.zeros((1,512),np.float32);part=samples[offset:offset+512];x[0,:len(part)]=part
            prob,h,c=self.session.run(None,{'x':x,'h':h,'c':c})
            probabilities.append(float(prob[0,0]))
        p=np.array(probabilities)
        # Two adjacent 32ms speech frames suffice; no minimum utterance duration.
        active=np.where((p[:-1]>=.25)&(p[1:]>=.25))[0]
        if not len(active):return None
        return int(active[0])*512,min(len(audio),int(active[-1]+2)*512)
