import '@fontsource-variable/golos-text'
import '@fontsource-variable/geologica'
import './styles.css'
import { MotionConfig } from 'framer-motion'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <MotionConfig reducedMotion="user" transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}>
      <App />
    </MotionConfig>
  </StrictMode>,
)
