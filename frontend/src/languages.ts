export const languages = [
  { code: 'auto', name: 'Auto-detect', native: 'Auto-detect', locale: 'en-IN' },
  { code: 'en', name: 'English', native: 'English', locale: 'en-IN' },
  { code: 'hi', name: 'Hindi', native: 'हिन्दी', locale: 'hi-IN' },
  { code: 'bn', name: 'Bengali', native: 'বাংলা', locale: 'bn-IN' },
  { code: 'mr', name: 'Marathi', native: 'मराठी', locale: 'mr-IN' },
  { code: 'te', name: 'Telugu', native: 'తెలుగు', locale: 'te-IN' },
  { code: 'ta', name: 'Tamil', native: 'தமிழ்', locale: 'ta-IN' },
  { code: 'gu', name: 'Gujarati', native: 'ગુજરાતી', locale: 'gu-IN' },
  { code: 'ur', name: 'Urdu', native: 'اردو', locale: 'ur-IN', rtl: true },
  { code: 'kn', name: 'Kannada', native: 'ಕನ್ನಡ', locale: 'kn-IN' },
  { code: 'or', name: 'Odia', native: 'ଓଡ଼ିଆ', locale: 'or-IN' },
  { code: 'ml', name: 'Malayalam', native: 'മലയാളം', locale: 'ml-IN' },
  { code: 'pa', name: 'Punjabi', native: 'ਪੰਜਾਬੀ', locale: 'pa-IN' },
  { code: 'as', name: 'Assamese', native: 'অসমীয়া', locale: 'as-IN' },
  { code: 'ne', name: 'Nepali', native: 'नेपाली', locale: 'ne-NP' },
  { code: 'es', name: 'Spanish', native: 'Español', locale: 'es-ES' },
  { code: 'fr', name: 'French', native: 'Français', locale: 'fr-FR' },
  { code: 'ar', name: 'Arabic', native: 'العربية', locale: 'ar-SA', rtl: true },
  { code: 'de', name: 'German', native: 'Deutsch', locale: 'de-DE' },
  { code: 'pt', name: 'Portuguese', native: 'Português', locale: 'pt-BR' },
  { code: 'ja', name: 'Japanese', native: '日本語', locale: 'ja-JP' },
]

export type Language = typeof languages[number]
export const findLanguage = (code: unknown) => languages.find(l => l.code === code)

const KEY = 'twiggy.voice.language'

export function savedLanguage() {
  try { return findLanguage(localStorage.getItem(KEY)) ?? languages[0] }
  catch { return languages[0] }
}

export function rememberLanguage(language: Language) {
  try { localStorage.setItem(KEY, language.code) } catch { /* Storage may be blocked. */ }
}
