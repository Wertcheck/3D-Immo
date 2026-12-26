import { createRoot } from 'react-dom/client'
import { App } from './App'
import './styles.css'
import { guardClosing } from './ui/saving'
import { startTheme } from './ui/theme'

startTheme()
guardClosing()
createRoot(document.getElementById('root')!).render(<App />)
