import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ToastContainer } from 'react-toastify'
import App from './App'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
    <ToastContainer
      position="top-center"
      theme="dark"
      autoClose={4500}
      hideProgressBar
      pauseOnFocusLoss={false}
      toastClassName="app-toast"
      role="status"
    />
  </StrictMode>,
)
