// No audio is uploaded until a voiced utterance has ended. Quiet/hidden releases tracks.
export class EndpointDetector {
 constructor(rate, silenceMs=900){this.rate=rate;this.silenceMs=silenceMs;this.reset()}
 reset(){this.frames=[];this.pre=[];this.voiced=0;this.silent=0;this.started=false;this.total=0}
 push(samples){
  const ms=samples.length/this.rate*1000;
  const rms=Math.sqrt(samples.reduce((n,x)=>n+x*x,0)/samples.length);
  if(!this.started){this.pre.push(samples);while(this.pre.reduce((n,x)=>n+x.length,0)>this.rate*.35)this.pre.shift();this.voiced=rms>.012?this.voiced+ms:0;if(this.voiced<180)return null;this.started=true;this.frames=this.pre.slice();this.pre=[]}
  else this.frames.push(samples);
  this.total+=ms;this.silent=rms>.012?0:this.silent+ms;
  if(this.silent>=this.silenceMs||this.total>=59000){const frames=this.frames;this.reset();return frames}return null;
 }
}
export function wav(frames,rate){const count=frames.reduce((n,f)=>n+f.length,0);const b=new ArrayBuffer(44+count*2),v=new DataView(b);function str(at,s){for(let i=0;i<s.length;i++)v.setUint8(at+i,s.charCodeAt(i))}str(0,'RIFF');v.setUint32(4,36+count*2,true);str(8,'WAVE');str(12,'fmt ');v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,rate,true);v.setUint32(28,rate*2,true);v.setUint16(32,2,true);v.setUint16(34,16,true);str(36,'data');v.setUint32(40,count*2,true);let at=44;for(const f of frames)for(const x of f){const y=Math.max(-1,Math.min(1,x));v.setInt16(at,y<0?y*32768:y*32767,true);at+=2}return new Uint8Array(b)}
export class VoiceSession {
 constructor(onUtterance,onState,onError){Object.assign(this,{onUtterance,onState,onError,active:false,epoch:0,listening:false,stream:null,ctx:null,node:null,timer:null})}
 async start(){
  this.stop();this.active=true;const epoch=this.epoch;this.onState('opening');
  try{
   const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
   if(epoch!==this.epoch){stream.getTracks().forEach(t=>t.stop());return}
   this.stream=stream;this.ctx=new AudioContext();await this.ctx.resume();await this.ctx.audioWorklet.addModule('/recorder-worklet.js');
   if(epoch!==this.epoch)return;
   this.detector=new EndpointDetector(this.ctx.sampleRate);this.node=new AudioWorkletNode(this.ctx,'kanshan-recorder');this.source=this.ctx.createMediaStreamSource(stream);this.source.connect(this.node);this.node.connect(this.ctx.destination);
   this.node.port.onmessage=e=>{if(!this.listening)return;const result=this.detector.push(e.data);if(this.detector.started)clearTimeout(this.timer);if(result){this.pause();this.onUtterance(wav(result,this.ctx.sampleRate))}};
   this.listen();
  }catch(e){if(epoch===this.epoch){this.stop();this.onError(e.name==='NotAllowedError'?'麦克风未开启，你也可以用文字交代。':'麦克风未能连接，请检查设备后重试。')}}
 }
 pause(){this.listening=false;clearTimeout(this.timer);this.detector?.reset()}
 listen(){if(!this.active||document.hidden||!this.node)return;this.pause();this.listening=true;this.onState('listening');this.timer=setTimeout(()=>this.stop(),12000)}
 stop(){this.epoch++;this.active=false;this.pause();this.node?.disconnect();this.source?.disconnect();this.stream?.getTracks().forEach(t=>t.stop());this.ctx?.close().catch(()=>{});this.stream=this.node=this.source=this.ctx=null;this.onState('idle')}
}
