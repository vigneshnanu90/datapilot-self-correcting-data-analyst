// Calls to the DataPilot server. The browser holds no credentials.
async function call(path,options){
 let response
 try{response=await fetch(path,{credentials:'same-origin',...options})}
 catch{throw new Error('The DataPilot server cannot be reached. Try again.')}
 const body=await response.json().catch(()=>null)
 if(!response.ok||!body)throw new Error(body?.error?.message||'The DataPilot server is not available. You can still run the sample.')
 return body
}

// attempt keeps the key of an unanswered request, so sending it again cannot start a second analysis.
export async function startRun({file,question,parent},attempt){
 if(attempt.file!==file||attempt.question!==question||attempt.parent!==parent?.id||!attempt.key)
  Object.assign(attempt,{file,question,parent:parent?.id,key:crypto.randomUUID()})
 if(parent)return call('/api/v1/runs/'+parent.id+'/follow-ups',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question,client_key:attempt.key})})
 const form=new FormData()
 form.append('file',file);form.append('question',question);form.append('client_key',attempt.key)
 return call('/api/v1/runs',{method:'POST',body:form})
}

export const acceptRun=id=>call('/api/v1/runs/'+id+'/acceptance',{method:'POST'})
