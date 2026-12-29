// Builds the demonstration in offline/dist. It opens from disk, without a server or keys.
const fs=require('fs')
const out='../offline/dist'
fs.rmSync(out,{recursive:true,force:true});fs.cpSync('../assets',out+'/assets',{recursive:true})
const result=require('esbuild').buildSync({nodePaths:process.env.NODE_PATH?[process.env.NODE_PATH]:[],entryPoints:['app.jsx'],bundle:true,minify:true,outfile:'../match.js',write:false,loader:{'.jpg':'file','.woff2':'file','.mp4':'file','.png':'file'},assetNames:'assets/[name]',legalComments:'none'})
for(const f of result.outputFiles){
 if(f.path.endsWith('match.js'))fs.writeFileSync(out+'/match.js',f.contents)
 if(f.path.endsWith('match.css'))for(const to of ['..',out])fs.writeFileSync(to+'/styles.css',f.contents)
}
const entry='<script type="module" src="/src/main.tsx"></script>',html=fs.readFileSync('../index.html','utf8')
if(!html.includes(entry))throw new Error('index.html changed')
fs.writeFileSync(out+'/index.html',html.replace('<div id="root">','<link rel="stylesheet" href="./styles.css"><div id="root">').replace(entry,'<script src="./match.js"></script>'))
