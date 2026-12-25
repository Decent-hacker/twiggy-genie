const formats = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus']

export type Listening = (stop: () => void) => void

export async function record(signal: AbortSignal, listening: Listening, level: (value: number) => void) {
  const mimeType = window.MediaRecorder && formats.find(type => MediaRecorder.isTypeSupported(type))
  if (!mimeType || !navigator.mediaDevices?.getUserMedia || !window.AudioContext) {
    throw new DOMException('', 'NotSupportedError')
  }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
  })
  let context: AudioContext | undefined
  let recorder: MediaRecorder | undefined
  let poll: number | undefined
  let limit: number | undefined
  let quiet: number | undefined
  try {
    // getUserMedia can't be aborted while the permission prompt is open.
    signal.throwIfAborted()
    context = new AudioContext()
    const analyser = context.createAnalyser()
    context.createMediaStreamSource(stream).connect(analyser)
    const samples = new Float32Array(analyser.fftSize)
    const mic = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: 32_000 })
    recorder = mic
    const chunks: Blob[] = []
    return await new Promise<Blob>((resolve, reject) => {
      const stop = () => { if (mic.state === 'recording') mic.stop() }
      signal.addEventListener('abort', () => reject(signal.reason), { once: true })
      mic.onerror = () => reject(new Error())
      mic.ondataavailable = e => { if (e.data.size) chunks.push(e.data) }
      mic.onstop = () => resolve(new Blob(chunks, { type: mic.mimeType || mimeType }))
      if (context?.state === 'suspended') context.resume().catch(reject)
      mic.start()
      listening(stop)
      const start = performance.now()
      let noise = 0
      let count = 0
      let lastSpeech = 0
      limit = window.setTimeout(stop, 29_000)
      quiet = window.setTimeout(stop, 8_000)
      poll = window.setInterval(() => {
        analyser.getFloatTimeDomainData(samples)
        let power = 0
        for (const sample of samples) power += sample * sample
        const rms = Math.sqrt(power / samples.length)
        level(Math.min(1, rms * 8))
        const now = performance.now()
        if (now - start < 300) {
          noise += (rms - noise) / ++count
        } else if (rms > Math.max(0.012, noise * 2.5)) {
          window.clearTimeout(quiet)
          lastSpeech = now
        } else if (lastSpeech && now - lastSpeech >= 1500) {
          stop()
        }
      }, 50)
    })
  } finally {
    window.clearInterval(poll)
    window.clearTimeout(limit)
    window.clearTimeout(quiet)
    stream.getTracks().forEach(track => track.stop())
    void context?.close().catch(() => {})
    if (recorder?.state === 'recording') recorder.stop()
  }
}
