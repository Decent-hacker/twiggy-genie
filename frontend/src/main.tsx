import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './style.css'

type Health = { restaurants: number, dishes: number, cities: string[] }

function App() {
  const [data, setData] = useState<Health>()
  const [error, setError] = useState(false)

  useEffect(() => {
    fetch('/api/health')
      .then(response => {
        if (!response.ok) throw new Error()
        return response.json()
      })
      .then(setData)
      .catch(() => setError(true))
  }, [])

  return <main>
    <header>Twiggy Genie <span>Local development</span></header>
    <h1>{data ? 'Catalogue online' : error ? 'API offline' : 'Checking API…'}</h1>
    {data && <>
      <p>{data.restaurants} restaurants · {data.dishes.toLocaleString('en-IN')} dishes</p>
      <p>{data.cities.join('  /  ')}</p>
    </>}
    {error && <p>Start the backend on port 8000 and refresh this page.</p>}
    <a href="http://127.0.0.1:8000/docs">Explore the API ↗</a>
  </main>
}

createRoot(document.getElementById('root')!).render(<App />)
