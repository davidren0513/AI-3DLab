import React,{useEffect,useState} from 'react';
import {Box,ArrowUpRight,Search,ArrowRight} from 'lucide-react';
import './gallery.css';

const when=t=>t&&!Number.isNaN(+new Date(t))?new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'short',day:'numeric'}).format(new Date(t)):'时间未知';
const state={completed:'已完成',failed:'打印失败',printing:'打印中',paused:'已暂停',unresolved:'状态待核对',cancelled:'已取消'};
const previewLabels={sliced_plate:'3MF 模型预览',cloud_plate:'配置板预览',reference_plate:'原模型参考',reference_model:'原模型参考'};

export default function Gallery({onNavigate}){
 const [data,setData]=useState(null),[error,setError]=useState(''),[query,setQuery]=useState('');
 useEffect(()=>{let live=true;const load=()=>fetch('/api/history',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('记录暂不可用');return r.json()}).then(d=>{if(live){setData(d);setError('')}}).catch(()=>live&&setError('无法读取打印记录'));load();addEventListener('printlab:refresh',load);return()=>{live=false;removeEventListener('printlab:refresh',load)}},[]);
 const allRows=(data?.items||[]).filter(r=>r.is_print_event);
 const matched=allRows.filter(r=>`${r.name} ${r.raw_filename||''} ${r.project_name||''}`.toLowerCase().includes(query.toLowerCase()));
 const rows=matched.slice(0,12);
 const isDirectLan=data?.source==='direct_lan';

 return <section className="gallery-section" aria-label="打印模型图册">
  <div className="section-heading gallery-heading">
   <div>
    <span className="eyebrow">PRINTED MODELS</span>
    <h2>我的打印图册</h2>
    <p>{isDirectLan?`直连读取 P1S SD 卡最近打印记录（共 ${allRows.length} 条），点击下方查看全部与延时摄影。`:'从最近一次开始，向下浏览打印记录。'}</p>
   </div>
   <div style={{display:'flex',gap:10,alignItems:'center',flexWrap:'wrap'}}>
    <label className="search-box"><Search size={18}/><input value={query} onChange={e=>setQuery(e.target.value)} placeholder="搜索模型" aria-label="搜索打印模型"/></label>
    {allRows.length>0&&<button className="text-link" onClick={()=>onNavigate('history')}>全部 {allRows.length} 条记录<ArrowRight size={16}/></button>}
   </div>
  </div>
  <p className="gallery-note">
   {isDirectLan?`来源：P1S 局域网直连 SD 卡（${data.lan_ip}）；含 .3mf 的记录自动展示模型缩略图。`:'当次切片、配置板预览与原模型参考分别标记。'}
   {data?.stale?' 连接中断，显示上次缓存记录。':''}
  </p>
  {error?<div className="quiet-empty">{error}</div>:!data?<div className="quiet-empty">正在读取打印记录…</div>:rows.length?(
   <div className="gallery-grid">
    {rows.map(r=><article className="gallery-card" key={r.id}>
     <div className="gallery-cover">
      {r.model_preview?.url?<img src={r.model_preview.url} loading="lazy" alt={`${r.name}的模型预览`} onError={e=>{e.currentTarget.style.display='none'}}/>:<div className="gallery-missing"><Box size={30} strokeWidth={1.2}/><span>{r.has_3mf?'点击加载预览':'G-code 缓存记录'}</span></div>}
      <span className="gallery-badge">{previewLabels[r.model_preview?.kind]||(r.has_3mf?'3MF 存档':'G-code')}</span>
     </div>
     <div className="gallery-card-content">
      <h3>{r.project_name||r.name}</h3>
      {r.project_name&&r.name!==r.project_name&&<p className="gallery-job">{r.name}</p>}
      <p>{when(r.started_at||r.created_at)} · {state[r.status]||r.status||'状态未知'}</p>
      <div className="gallery-links">
       {r.project_id&&<button onClick={()=>onNavigate(`projects/${r.project_id}`)}>查看项目 <ArrowUpRight size={15}/></button>}
       <button onClick={()=>onNavigate('history')}>查看历史详情 <ArrowUpRight size={15}/></button>
      </div>
     </div>
    </article>)}
   </div>
  ):<div className="quiet-empty">{query?'没有找到符合条件的打印记录。':(data?.state==='unconfigured'?data.message:'还没有捕获到打印记录。')}</div>}
 </section>;
}
