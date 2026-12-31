import React from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import './index.css'

const browserFetch = window.fetch.bind(window)
window.fetch = (input, init = {}) => {
  const url = typeof input === 'string' ? input : input?.url || ''
  if (url.includes('/api/admin/')) {
    const token = localStorage.getItem('streetlane-admin-session')
    if (token) {
      const headers = new Headers(init.headers || (input instanceof Request ? input.headers : undefined))
      headers.set('Authorization', `Bearer ${token}`)
      init = { ...init, headers }
    }
  }
  return browserFetch(input, init)
}

createRoot(document.getElementById('root')).render(
  <React.StrictMode><App /></React.StrictMode>,
)
