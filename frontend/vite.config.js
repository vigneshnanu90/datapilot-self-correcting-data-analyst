import {cpSync} from 'node:fs'
import {defineConfig} from 'vite'
import react from '@vitejs/plugin-react'

const courtside={
 name:'courtside',
 // Films and posters are requested by name while the application runs.
 writeBundle(){cpSync('assets','dist/assets',{recursive:true})}
}

export default defineConfig({
 base:'./',publicDir:false,plugins:[react(),courtside],
 server:{host:'localhost',port:5173,strictPort:true,proxy:{'/api':'http://127.0.0.1:8000'}},
 build:{assetsInlineLimit:0,chunkSizeWarningLimit:1000,rollupOptions:{output:{entryFileNames:'assets/app.js',chunkFileNames:'assets/[name].js',assetFileNames:'assets/[name][extname]'}}}
})
