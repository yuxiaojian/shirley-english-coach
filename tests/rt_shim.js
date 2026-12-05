// Stands in for RTCPeerConnection and plays OpenAI's side of the Realtime events, offline.
// The answer SDP from tests/fake_openai.py names the session kind (translate | ask | sayit | buddy); the laptop relay
// (no kind) is an Ask session. window.__rtSent logs every client event; window.__rtSentByKind splits them by kind.
// window.__translateArgs (set by a test) replaces the Translate card, e.g. to send a reply the page must drop.
window.__rtSent = [];
window.__rtSentByKind = { translate: [], ask: [], sayit: [], buddy: [], register: [] };
let n = 0;
class FakeDC extends EventTarget {
  constructor(pc) { super(); this.pc = pc; this.readyState = 'connecting'; setTimeout(() => { this.readyState = 'open'; this.dispatchEvent(new Event('open')); }, 50); }
  send(s) { const ev = JSON.parse(s); window.__rtSent.push(ev); (window.__rtSentByKind[this.pc.kind] || []).push(ev); window.__rtHandle(this, ev); }
  close() { this.readyState = 'closed'; }
}
class FakePC extends EventTarget {
  constructor() { super(); this.connectionState = 'new'; this.kind = 'ask'; window.__pcCount = (window.__pcCount || 0) + 1; }
  addTrack(t) { window.__trackEnabledLog = []; this.t = t; }
  createDataChannel(name) { window.__dcName = name; return (this.dc = new FakeDC(this)); }
  async createOffer() { return { type: 'offer', sdp: 'v=0 fake-offer' }; }
  async setLocalDescription() {}
  async setRemoteDescription(a) {
    window.__answer = a.sdp; this.connectionState = 'connected';
    const m = /kind=(\w+)/.exec(a.sdp); if (m) this.kind = m[1];
    window.__pcKinds = (window.__pcKinds || []).concat(this.kind);
    try {   // a remote audio track, like Shirley's voice, so the page can record it
      const ctx = new AudioContext(), osc = ctx.createOscillator(), dst = ctx.createMediaStreamDestination();
      osc.connect(dst); osc.start();
      setTimeout(() => this.ontrack && this.ontrack({ streams: [dst.stream], track: dst.stream.getAudioTracks()[0] }), 0);
    } catch (e) {}
  }
  close() { this.connectionState = 'closed'; }
}
window.RTCPeerConnection = FakePC;
const USAGE1 = { input_tokens: 500, input_token_details: { audio_tokens: 40, text_tokens: 460 }, output_tokens: 120, output_token_details: { text_tokens: 120, audio_tokens: 0 } };
const USAGE2 = { input_tokens: 600, input_token_details: { audio_tokens: 40 }, output_tokens: 200, output_token_details: { audio_tokens: 180 } };
window.__rtHandle = (dc, ev) => {
  const emit = (o, d = 40) => setTimeout(() => dc.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(o) })), d);
  const kind = dc.pc.kind;
  if (kind === 'sayit') {
    if (ev.type === 'input_audio_buffer.commit') {
      emit({ type: 'input_audio_buffer.committed', item_id: 'item_s' });
      emit({ type: 'conversation.item.input_audio_transcription.delta', item_id: 'item_s', delta: 'I realy' }, 60);
      emit({ type: 'conversation.item.input_audio_transcription.completed', item_id: 'item_s', transcript: 'I realy like this coffee' }, 120);
    }
    return;
  }
  if (kind === 'register') {   // the register customer: hands-free, scripted by window.__regSays; order_done from window.__orderDone
    if (!window.__regSay || window.__regDc !== dc) {
      window.__regDc = dc;
      window.__regSay = () => {   // the customer's next scripted line, as audio with a transcript
        const said = (window.__regSays || []).shift() || 'Okay, thanks!';
        const ms = window.__regMs || 300;
        emit({ type: 'response.created' }, 10);
        emit({ type: 'output_audio_buffer.started' }, 30);
        emit({ type: 'response.output_audio_transcript.delta', delta: said }, 50);
        emit({ type: 'response.output_audio_transcript.done', transcript: said }, 70);
        emit({ type: 'response.done', response: { status: 'completed', output: [{ type: 'message', content: [{ type: 'output_audio', transcript: said }] }] } }, ms);
        emit({ type: 'output_audio_buffer.stopped' }, ms + 20);
      };
      window.__regHear = (text) => {   // the barista speaks: server VAD, her transcript, then the customer answers
        const item = 'item_r' + (++n);
        emit({ type: 'input_audio_buffer.speech_started' }, 5);
        emit({ type: 'input_audio_buffer.committed', item_id: item }, 40);
        emit({ type: 'conversation.item.input_audio_transcription.completed', item_id: item, transcript: text }, 80);
        setTimeout(() => window.__regSay(), 100);
      };
    }
    if (ev.type === 'response.create' && ev.response && ev.response.tool_choice && ev.response.tool_choice.name === 'order_done') {
      const id = 'call_r' + (++n), args = JSON.stringify(window.__orderDone || { lines: [], to_go: null, terms: [], better_line: null, tip: '' });
      emit({ type: 'response.created' }, 10);
      emit({ type: 'response.function_call_arguments.done', call_id: id, name: 'order_done', arguments: args }, 60);
      emit({ type: 'response.done', response: { status: 'completed', output: [{ type: 'function_call', call_id: id, name: 'order_done', arguments: args }] } }, 80);
      return;
    }
    if (ev.type === 'response.create') window.__regSay();
    if (ev.type === 'response.cancel') { window.__regCancelled = true; emit({ type: 'response.done', response: { status: 'cancelled', output: [] } }, 10); }
    return;
  }
  if (kind === 'buddy') {   // a voice chat: his words come back as an input transcript, Buddy's as an audio transcript
    if (ev.type === 'input_audio_buffer.commit') {
      const item = 'item_b' + (++n);
      emit({ type: 'input_audio_buffer.committed', item_id: item }, 10);
      emit({ type: 'conversation.item.input_audio_transcription.completed', item_id: item,
             transcript: window.__buddyHeard || 'Why is the sky blue?' }, 120);
    }
    if (ev.type === 'response.create') {
      const said = window.__buddySays || 'Great question! Sunlight bounces off tiny bits of air, and blue light bounces the most. What color do you think sunsets are?';
      const half = Math.floor(said.length / 2);
      emit({ type: 'response.created' }, 20);
      emit({ type: 'output_audio_buffer.started' }, 60);
      emit({ type: 'response.output_audio_transcript.delta', delta: said.slice(0, half) }, 80);
      emit({ type: 'response.output_audio_transcript.delta', delta: said.slice(half) }, 100);
      emit({ type: 'response.output_audio_transcript.done', transcript: said }, 140);
      emit({ type: 'response.done', response: { status: 'completed', output: [{ type: 'message', content: [{ type: 'output_audio', transcript: said }] }], usage: USAGE2 } }, window.__buddyMs || 600);
      emit({ type: 'output_audio_buffer.stopped' }, (window.__buddyMs || 600) + 30);
    }
    if (ev.type === 'response.cancel') emit({ type: 'response.done', response: { status: 'cancelled', output: [] } });
    return;
  }
  if (ev.type === 'response.create' && ev.response.tool_choice === 'required') {
    const id = 'call_' + (++n);
    const card = kind === 'translate'
      ? (window.__translateArgs || { heard: '我想点一杯不加糖的咖啡。', mode: 'translate', english: "I'd like a coffee with no sugar, please.", tip: '',
          speak: "I'd like a coffee with no sugar, please.", card_keep: true, card_front: '不加糖的咖啡' })
      : { heard: '明天会下雨吗？', mode: 'translate', english: 'Is it going to rain tomorrow?', tip: '', pronunciation: n === 2 ? 'Say "rain" with one clear vowel, not "ren".' : '',
          speak: 'Is it going to rain tomorrow?', reply: 'It might! Check the weather app before you go out.', card_keep: true, card_front: '明天会下雨吗？' };
    const args = JSON.stringify(card);
    emit({ type: 'response.created' });
    emit({ type: 'response.function_call_arguments.done', call_id: id, name: 'show_card', arguments: args });
    emit({ type: 'response.done', response: { status: 'completed', output: [{ type: 'function_call', call_id: id, name: 'show_card', arguments: args }], usage: USAGE1 } });
  }
  if (ev.type === 'response.create' && ev.response.tool_choice === 'none') {
    emit({ type: 'response.created' }, 20); emit({ type: 'output_audio_buffer.started' }, 60);
    emit({ type: 'response.done', response: { status: 'completed', output: [{ type: 'message', content: [{ type: 'output_audio', transcript: 'x' }] }], usage: USAGE2 } }, 1500);
    emit({ type: 'output_audio_buffer.stopped' }, 1550);
  }
  if (ev.type === 'response.cancel') emit({ type: 'response.done', response: { status: 'cancelled', output: [] } });
};
