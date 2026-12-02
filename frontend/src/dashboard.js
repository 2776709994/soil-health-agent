import { createApp } from 'vue'
import '../../engine/group-calculator.js'
import SoilDashboard from './components/SoilDashboard.vue'
import './styles/workspace-theme.css'
import './styles/workspace-header.css'
import './styles/diagnosis-dashboard.css'
import './styles/motion.css'

createApp(SoilDashboard).mount('#app')
