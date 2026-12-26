import { readFileSync } from 'node:fs'
import { defineConfig, type Plugin } from 'vite'

/** The speech detector's own files, served by us. It asks for them by these names. */
const detector: Plugin = {
  name: 'speech-detector',
  apply: 'build',
  generateBundle() {
    for (const file of [
      '@ricky0123/vad-web/dist/vad.worklet.bundle.min.js',
      '@ricky0123/vad-web/dist/silero_vad_v5.onnx',
      'onnxruntime-web/dist/ort-wasm-simd-threaded.wasm',
      'onnxruntime-web/dist/ort-wasm-simd-threaded.mjs',
    ]) {
      this.emitFile({ type: 'asset', fileName: 'assets/vad/' + file.split('/').pop(), source: readFileSync('node_modules/' + file) })
    }
  },
}

export default defineConfig({
  plugins: [detector],
  server: {
    host: '127.0.0.1',
    strictPort: true,
    proxy: { '/api': 'http://127.0.0.1:8000' }
  }
})
