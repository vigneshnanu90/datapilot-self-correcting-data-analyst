import {defineConfig} from '@playwright/test'
// PYTHON names the interpreter with backend/requirements.txt. The database comes from .env or DATABASE_URL.
const url='http://localhost:8010'
export default defineConfig({
 testDir:'e2e',outputDir:'coverage/browser',workers:1,timeout:540000,reporter:'list',
 use:{baseURL:url,viewport:{width:1440,height:900}},
 webServer:{command:`"${process.env.PYTHON||'python'}" ../tests/product/simulated_server.py 8010`,url:url+'/api/ready',timeout:60000,reuseExistingServer:!process.env.CI}
})
