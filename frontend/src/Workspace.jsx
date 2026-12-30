import React,{useRef,useState} from 'react'
import {Upload,ArrowRight,FileSpreadsheet,Check,Download,X} from 'lucide-react'
import {acceptRun,startRun} from './features/live.js'
import './workspace.css'

export function Workspace({start,sample,watch,draft,save}){
 const [error,warn]=useState('')
 const [drag,over]=useState(false)
 const [sending,send]=useState(false),attempt=useRef({})
 const {file,question,parent}=draft
 async function run(){
  send(true);warn('')
  try{const started=await startRun(draft,attempt.current);save(d=>({...d,sent:started.id}));watch(started)}
  catch(e){warn(e.message);send(false)}
 }
 function choose(f){
  over(false)
  if(!f)return
  if(!/\.csv$/i.test(f.name)||!f.size){warn('Choose a non-empty CSV file.');return}
  warn('');save(d=>({...d,file:f,parent:null}))
 }
 return <section className="report setup">
 <small><i/>Courtside　/　Analysis workspace</small>
 <h2>Set up the <em>play.</em></h2>
 <div className="setupGrid">
 <div>
 <small>01　Sales data</small>
 <label className={'dropzone '+(drag?'over':'')} onDragOver={e=>{e.preventDefault();over(true)}} onDragLeave={()=>over(false)} onDrop={e=>{e.preventDefault();choose(e.dataTransfer.files[0])}}>
 <input type="file" accept=".csv,text/csv" aria-label="Choose CSV" onChange={e=>{choose(e.target.files[0]);e.target.value=''}}/>
 {file?<FileSpreadsheet/>:<Upload/>}
 <strong>{file?.name||parent?.filename||'Drop your CSV here'}</strong>
 {file?Math.ceil(file.size/1024)+' KB · Choose another file':parent?'Already uploaded · Choose another file':'or browse files'}
 </label>
 {(file||parent)&&<button onClick={()=>save({...draft,file:null,parent:null})}><X/>Remove file</button>}
 {error&&<p role="alert">{error}</p>}
 </div>
 <div><small>02　Business question</small>
 <textarea aria-label="Business question" placeholder="Which category lost the most revenue last month?" maxLength={500} value={question} onChange={e=>save({...draft,question:e.target.value})}/>
 <button className="suggest" onClick={()=>save({...draft,question:'Which category had the biggest revenue drop in September vs August, and which region contributed most?'})}>Use example question <ArrowRight/></button>
 </div></div>
 <div className="actions"><button className="solid" disabled={sending||!(file||parent)||question.trim().length<3} onClick={run}>Run analysis <ArrowRight/></button><button onClick={()=>start()}>Run sample</button><button onClick={sample}>Preview sample report</button></div>
 <p className="note">Your CSV is stored on the DataPilot server. The AI model receives your question, column names, column summaries and calculated results, not your rows. The sample uses separate demo data.</p>
 </section>
}

export function Results({report,followUp}){
 const [accepted,accept]=useState(!!report.accepted_at),[error,warn]=useState('')
 async function confirm(){
  try{if(report.run_id)await acceptRun(report.run_id);accept(true);warn('')}catch(e){warn(e.message)}
 }
 return <section className="report setup">
 <small><Check/>Reviewer approved　/　{report.filename}</small>
 <h2>{report.headline}</h2><p>{report.answer}</p>
 {report.ranking&&<div className="box"><small id="ranking">{report.ranking.title}</small><div className="ranking" tabIndex="0" role="region" aria-labelledby="ranking"><table><thead><tr>{report.ranking.columns.map((c,i)=><th scope="col" key={i}>{c}</th>)}</tr></thead><tbody>{report.ranking.rows.map(r=><tr key={r[1]}>{r.map((v,i)=><td key={i}>{v}</td>)}</tr>)}</tbody></table></div></div>}
 {report.charts.map((c,i)=><figure className="box" key={i}><small>{c.title}</small><img alt={c.title} src={c.url}/><a download href={c.url}>Download PNG</a></figure>)}
 <details><summary>Agent conversation</summary>{report.events.map((e,i)=><p key={i}><b>{e.from}</b>　{e.message}</p>)}</details>
 <div className="actions"><button className="solid" disabled={accepted&&!!report.run_id} onClick={confirm}><Check/>{accepted?'Accepted':'Accept answer'}</button><button onClick={followUp}>Ask a follow-up</button><a download href={report.script}>analysis.py</a><button onClick={()=>window.print()}><Download/>Print / PDF</button></div>{error&&<p role="alert">{error}</p>}</section>
}
