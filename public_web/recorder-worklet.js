// AudioWorklet sends mono samples only while explicitly connected by the active voice session.
class KanshanRecorder extends AudioWorkletProcessor {
 process(inputs,outputs){const channel=inputs[0]?.[0];if(channel)this.port.postMessage(new Float32Array(channel));for(const output of outputs)for(const ch of output)ch.fill(0);return true}
}
registerProcessor('kanshan-recorder',KanshanRecorder);
