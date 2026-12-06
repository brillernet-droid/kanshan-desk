import fs from 'node:fs';import assert from 'node:assert/strict';
const src=fs.readFileSync(new URL('../public_web/voice.js',import.meta.url),'utf8');const {EndpointDetector,wav}=await import('data:text/javascript;base64,'+Buffer.from(src).toString('base64'));
const rate=16000,block=(v)=>new Float32Array(160).fill(v);
let d=new EndpointDetector(rate);for(let i=0;i<1200;i++)assert.equal(d.push(block(0)),null);assert.equal(d.started,false);
for(let i=0;i<10;i++)d.push(block(.1));for(let i=0;i<100;i++)assert.equal(d.push(block(0)),null);assert.equal(d.started,false);
for(let i=0;i<25;i++)d.push(block(.08));assert.equal(d.started,true);for(let i=0;i<89;i++)assert.equal(d.push(block(0)),null);const frames=d.push(block(0));assert.ok(frames?.length);assert.equal(d.started,false);
const bytes=wav(frames,rate);assert.equal(Buffer.from(bytes.subarray(0,4)).toString(),'RIFF');assert.equal(new DataView(bytes.buffer).getUint32(24,true),16000);
d=new EndpointDetector(rate);let max;for(let i=0;i<6100&&!max;i++)max=d.push(block(.08));assert.ok(max);assert.ok(max.reduce((n,f)=>n+f.length,0)/rate<=60);
console.log('PASS: silence, short noise, speech onset, 900ms endpoint, reset, WAV header, 60s limit');
