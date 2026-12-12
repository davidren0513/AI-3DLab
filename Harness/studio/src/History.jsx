import React,{useEffect,useMemo,useRef,useState} from 'react';
import {Printer,Search,RefreshCw,ArrowUpRight,FolderOpen,Download,ExternalLink,Film,Trash2,CheckSquare,Square,X,AlertTriangle,CheckCircle2,Play,Pause,RotateCcw,ChevronLeft,ChevronRight,Wallet,Clock3} from 'lucide-react';
import {requestJson} from './request-json';
import SdStorageBar from './SdStorageBar';
import CostLedger from './CostLedger';
import './history.css';

const states={completed:'设备已完成',failed:'打印失败',cancelled:'已取消',printing:'正在打印',paused:'已暂停',archived:'仅存档 · 未确认开打',unresolved:'结束状态待核对'};
const when=t=>t?new Date(t).toLocaleString('zh-CN',{year:'numeric',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'}):'时间未记录';
const duration=n=>n==null?'用时未记录':n<60?`${n} 秒`:`${Math.floor(n/3600)} 小时 ${Math.floor(n%3600/60)} 分`;
const fmtBytes=n=>!n?'':n>1073741824?`${(n/1073741824).toFixed(2)} GB`:n>1048576?`${(n/1048576).toFixed(1)} MB`:`${Math.max(1,Math.round(n/1024))} KB`;

const VIDEO_SPEEDS=[
 {label:'0.5×',fps:10},
 {label:'1×',fps:20},
 {label:'2×',fps:40},
];

function bambuStudioHref(relUrl){
 if(!relUrl)return '';
 const abs=typeof window!=='undefined'?`${window.location.origin}${relUrl}`:relUrl;
 const isWin=typeof navigator!=='undefined'&&/Windows/i.test(navigator.userAgent||'');
 return isWin?`bambustudio://open?file=${encodeURIComponent(abs)}`:`bambustudioopen://${encodeURIComponent(abs)}`;
}

async function postCsrfJson(url,body){
 const session=await requestJson('/api/prepared/session');
 return requestJson(url,{
  method:'POST',
  headers:{'Content-Type':'application/json','X-PrintLab-CSRF':session.csrf_token},
  body:JSON.stringify(body),
 });
}

function buildPageNumbers(current,total){
 if(total<=7)return Array.from({length:total},(_,i)=>i+1);
 const pages=[1];
 const left=Math.max(2,current-1);
 const right=Math.min(total-1,current+1);
 if(left>2)pages.push('…');
 for(let p=left;p<=right;p++)pages.push(p);
 if(right<total-1)pages.push('…');
 pages.push(total);
 return pages;
}

export default function History({onNavigate}){
 const [activeTab,setActiveTab]=useState('records');
 const [data,setData]=useState(null),[error,setError]=useState(''),[notice,setNotice]=useState(''),[loading,setLoading]=useState(false),[query,setQuery]=useState(''),[filter,setFilter]=useState('all');
 const [pageSize,setPageSize]=useState(()=>{try{const v=Number(localStorage.getItem('bambulab-history-page-size'));return v===20?20:10}catch{return 10}});
 const [page,setPage]=useState(1);
 const [batchMode,setBatchMode]=useState(false),[selectedIds,setSelectedIds]=useState(()=>new Set()),[confirmOpen,setConfirmOpen]=useState(false),[deleting,setDeleting]=useState(false);

 // Inline timelapse video preview modal
 const [previewTl,setPreviewTl]=useState(null);
 const [videoPlaying,setVideoPlaying]=useState(true);
 const [videoFps,setVideoFps]=useState(20);
 const [videoNonce,setVideoNonce]=useState(1);
 const [videoReady,setVideoReady]=useState(false);
 const [videoError,setVideoError]=useState('');
 const listTopRef=useRef(null);

 const loadHistory=async(force=false)=>{
  setLoading(true);
  try{
   const r=await fetch(force?'/api/history?force=1':'/api/history',{cache:'no-store'});
   if(!r.ok)throw Error('无法读取打印历史');
   const next=await r.json();
   setData(next);setError('');
  }catch(e){setError(e.message)}
  finally{setLoading(false)}
 };

 useEffect(()=>{
  let alive=true;
  const run=()=>{if(alive)loadHistory(false)};
  run();
  const timer=setInterval(run,120000);
  addEventListener('printlab:refresh',run);
  return()=>{alive=false;clearInterval(timer);removeEventListener('printlab:refresh',run)}
 },[]);

 useEffect(()=>{
  if(!previewTl)return;
  const onKey=e=>{if(e.key==='Escape')setPreviewTl(null)};
  document.addEventListener('keydown',onKey);
  document.body.style.overflow='hidden';
  return()=>{document.removeEventListener('keydown',onKey);document.body.style.overflow=''};
 },[previewTl]);

 const isDirectLan=data?.source==='direct_lan';
 const allItems=data?.items||[];
 const timelapses=data?.timelapses||[];
 const items=useMemo(()=>allItems.filter(r=>(filter==='all'||(filter==='3mf'&&r.has_3mf)||(filter==='linked'&&r.origin==='linked_project')||(filter==='external'&&r.origin==='external'))&&`${r.name} ${r.raw_filename||''} ${r.project_name||''}`.toLowerCase().includes(query.toLowerCase())),[allItems,filter,query]);
 const filteredTimelapses=useMemo(()=>timelapses.filter(t=>t.name.toLowerCase().includes(query.toLowerCase())),[timelapses,query]);

 const activeTotal=filter==='timelapse'?filteredTimelapses.length:items.length;
 const totalPages=Math.max(1,Math.ceil(activeTotal/pageSize));
 const safePage=Math.min(page,totalPages);
 const startIdx=(safePage-1)*pageSize;
 const shownItems=items.slice(startIdx,startIdx+pageSize);
 const shownTimelapses=filteredTimelapses.slice(startIdx,startIdx+pageSize);

 function changePageSize(sz){
  setPageSize(sz);
  setPage(1);
  try{localStorage.setItem('bambulab-history-page-size',String(sz))}catch{}
 }

 function goToPage(nextPage){
  const clamped=Math.max(1,Math.min(totalPages,nextPage));
  setPage(clamped);
  listTopRef.current?.scrollIntoView({behavior:'smooth',block:'start'});
 }

 function openVideoPreview(tl){
  setPreviewTl(tl);
  setVideoPlaying(true);
  setVideoFps(20);
  setVideoReady(false);
  setVideoError('');
  setVideoNonce(n=>n+1);
 }

 const deletableMap=useMemo(()=>{
  const map=new Map();
  for(const r of allItems){
   if(r.source==='p1s_sdcard'&&r.raw_filename){
    map.set(r.id,{
     id:r.id,
     name:r.name,
     folder:r.sd_folder||'/cache',
     filename:r.raw_filename,
     size:r.total_sd_bytes||r.file_size||0,
     sibling_gcodes:r.sibling_gcodes||[],
     thumb_filename:null,
    });
   }
  }
  for(const tl of timelapses){
   if(tl.raw_filename||tl.name){
    map.set(tl.id,{
     id:tl.id,
     name:tl.name,
     folder:tl.sd_folder||'/timelapse',
     filename:tl.raw_filename||tl.name,
     size:tl.size||0,
     sibling_gcodes:[],
     thumb_filename:tl.thumb_filename||null,
    });
   }
  }
  return map;
 },[allItems,timelapses]);

 const selectedRecords=useMemo(()=>{
  const out=[];
  for(const id of selectedIds){
   const rec=deletableMap.get(id);
   if(rec)out.push(rec);
  }
  return out;
 },[selectedIds,deletableMap]);

 const selectedBytes=useMemo(()=>selectedRecords.reduce((s,r)=>s+(r.size||0),0),[selectedRecords]);

 function toggleSelect(id){
  if(!deletableMap.has(id))return;
  setSelectedIds(prev=>{
   const next=new Set(prev);
   if(next.has(id))next.delete(id);else next.add(id);
   return next;
  });
 }

 function toggleBatchMode(){
  setBatchMode(v=>{
   if(v)setSelectedIds(new Set());
   return !v;
  });
  setNotice('');
 }

 function selectCurrentPage(){
  const list=filter==='timelapse'?shownTimelapses:shownItems;
  setSelectedIds(prev=>{
   const next=new Set(prev);
   for(const item of list){
    if(deletableMap.has(item.id))next.add(item.id);
   }
   return next;
  });
 }

 function clearSelection(){setSelectedIds(new Set())}

 async function confirmBatchDelete(){
  if(!selectedRecords.length||deleting)return;
  setDeleting(true);
  setError('');
  setNotice('');
  try{
   const payload={items:selectedRecords.map(({folder,filename,size,sibling_gcodes,thumb_filename})=>({folder,filename,size,sibling_gcodes,thumb_filename}))};
   const res=await postCsrfJson('/api/device/lan/history/delete',payload);
   setConfirmOpen(false);
   setSelectedIds(new Set());
   const freed=fmtBytes(res.freed_bytes||selectedBytes);
   const failNote=res.failed_count?`（${res.failed_count} 条删除失败）`:'';
   setNotice(`已从 P1S SD 卡删除 ${res.deleted_count} 条记录${freed?`，释放约 ${freed}`:''}${failNote}。`);
   await loadHistory(true);
  }catch(e){
   setError(`批量删除失败：${e.message}`);
   setConfirmOpen(false);
  }finally{
   setDeleting(false);
  }
 }

 const streamUrl=previewTl&&videoPlaying
  ?`/api/device/lan/history/timelapse-stream?file=${encodeURIComponent(previewTl.raw_filename||previewTl.name)}&fps=${videoFps}&loop=1&v=${videoNonce}`
  :'';

 const pageNumbers=buildPageNumbers(safePage,totalPages);

 return <section className="history-page">
  <header className="page-heading">
   <div>
    <span className="eyebrow">PRINT HISTORY & COST LEDGER</span>
    <h1>每一次打印，都在这里。</h1>
    <p>{isDirectLan?`已直连读取 P1S（${data.lan_ip}）SD 卡打印缓存、存储分布与延时摄影，并自动汇总耗材与电费成本账本。`:'汇集工作台项目、设备打印历史记录与成本账本。'}</p>
   </div>
   <div className="device-heading-actions">
    {activeTab==='records'&&isDirectLan&&<button className={`button ${batchMode?'primary':'secondary'}`} onClick={toggleBatchMode}>
     <CheckSquare size={17}/>{batchMode?'退出批量管理':'批量管理'}
    </button>}
    {activeTab==='records'&&<button className="button secondary" disabled={loading} onClick={()=>loadHistory(true)}>
     <RefreshCw size={18} className={loading?'spin':''}/>{loading?'正在同步 SD 卡…':'刷新记录'}
    </button>}
   </div>
  </header>

  <div className="history-main-tabs" role="tablist" aria-label="打印历史功能视图">
   <button type="button" role="tab" aria-selected={activeTab==='records'} className={activeTab==='records'?'active':''} onClick={()=>setActiveTab('records')}>
    <Clock3 size={16}/>打印记录与 SD 卡
   </button>
   <button type="button" role="tab" aria-selected={activeTab==='ledger'} className={activeTab==='ledger'?'active':''} onClick={()=>setActiveTab('ledger')}>
    <Wallet size={16}/>打印成本账本
   </button>
  </div>

  {activeTab==='ledger'?<CostLedger/>:<>
  {notice&&<div className="history-notice" role="status"><CheckCircle2 size={17}/><span>{notice}</span><button className="icon-button" onClick={()=>setNotice('')} aria-label="关闭提示"><X size={15}/></button></div>}
  {(error||data?.stale)&&<p className="inline-error" role="alert">{error||data.message} {data?.updated_at?`上次成功：${when(data.updated_at)}`:''}</p>}

  {isDirectLan&&<SdStorageBar onCleaned={()=>loadHistory(true)}/>}

  {!data&&!error?<p className="muted" role="status">正在读取 P1S SD 卡打印历史…</p>:<>
   <div className="history-summary">
    <div><strong>{data?.counts?.prints??'—'}</strong><span>SD 卡打印记录</span></div>
    <div><strong>{allItems.filter(x=>x.has_3mf).length}</strong><span>含 .3mf 源文件</span></div>
    <div><strong>{data?.counts?.timelapses??timelapses.length}</strong><span>延时摄影视频</span></div>
    <div><strong>{data?.counts?.linked??0}</strong><span>关联工作台项目</span></div>
   </div>

   <p className="history-coverage">
    记录起于 {when(data?.coverage?.from)} · 最近同步 {when(data?.updated_at)}。
    {isDirectLan?' 来源为 P1S 局域网直连 SD 卡（/cache 与 /timelapse）及实时 MQTT 状态；含 .3mf 文件首次查看时自动提取内置模型预览图并本地缓存。':' 数据来自已连接的打印管理服务。'}
   </p>

   <div className="collection-toolbar" ref={listTopRef}>
    <div className="filter-tabs" aria-label="打印记录筛选">
     {[
      ['all',`全部打印 (${allItems.length})`],
      ['3mf',`含 3MF 预览 (${allItems.filter(x=>x.has_3mf).length})`],
      ['linked',`工作台项目 (${data?.counts?.linked??0})`],
      ['timelapse',`延时摄影 (${timelapses.length})`],
     ].map(([id,label])=><button key={id} className={filter===id?'selected':''} aria-pressed={filter===id} onClick={()=>{setFilter(id);setPage(1)}}>{label}</button>)}
    </div>
    <label className="search-box"><Search size={18}/><input aria-label="搜索打印历史" placeholder="搜索模型名称或文件名" value={query} onChange={e=>{setQuery(e.target.value);setPage(1)}}/></label>
   </div>

   {batchMode&&isDirectLan&&<div className="history-batch-bar">
    <div className="history-batch-info">
     <strong>已选择 {selectedRecords.length} 项</strong>
     {selectedBytes>0&&<span>预计释放 SD 卡空间 {fmtBytes(selectedBytes)}（含配对 G-code）</span>}
    </div>
    <div className="history-batch-actions">
     <button className="button secondary" type="button" onClick={selectCurrentPage}>全选当前页</button>
     <button className="button secondary" type="button" disabled={!selectedRecords.length} onClick={clearSelection}>取消全选</button>
     <button className="button danger" type="button" disabled={!selectedRecords.length||deleting} onClick={()=>setConfirmOpen(true)}>
      <Trash2 size={16}/>删除所选 ({selectedRecords.length})
     </button>
    </div>
   </div>}

   {/* List meta bar + 10 / 20 per-page selector */}
   <div className="history-list-bar">
    <p className="history-count">
     共 <strong>{activeTotal}</strong> 条{filter==='timelapse'?'延时摄影':'记录'}
     {activeTotal>0?`，当前第 ${safePage} / ${totalPages} 页（显示 ${startIdx+1}–${Math.min(activeTotal,startIdx+pageSize)} 条）`:''}
    </p>
    <div className="history-pagesize" role="group" aria-label="每页显示条数">
     <span>每页显示</span>
     {[10,20].map(sz=><button key={sz} type="button" className={pageSize===sz?'active':''} aria-pressed={pageSize===sz} onClick={()=>changePageSize(sz)}>{sz} 条</button>)}
    </div>
   </div>

   {filter==='timelapse'?(
    shownTimelapses.length?(
     <div className="history-list">
      {shownTimelapses.map(tl=>{
       const checked=selectedIds.has(tl.id);
       const canPreview=isDirectLan&&(tl.raw_filename||tl.name).toLowerCase().endsWith('.avi');
       return <article className={`history-record ${batchMode?'selectable':''} ${checked?'selected':''}`} key={tl.id} onClick={batchMode?()=>toggleSelect(tl.id):undefined}>
        {batchMode&&<button type="button" className="history-check-btn" aria-label={checked?'取消勾选':'勾选此条'} onClick={e=>{e.stopPropagation();toggleSelect(tl.id)}}>{checked?<CheckSquare size={20}/>:<Square size={20}/>}</button>}
        <div className="history-photo">
         <button
          type="button"
          className="history-thumb-btn"
          disabled={!canPreview}
          onClick={e=>{e.stopPropagation();if(canPreview)openVideoPreview(tl)}}
          title={canPreview?'点击在线播放延时视频':tl.name}
         >
          {tl.thumb_url?<img src={tl.thumb_url} alt={tl.name} loading="lazy"/>:<span className="history-thumb-fallback"><Film size={24}/></span>}
          {canPreview&&<span className="history-play-badge" aria-hidden="true"><Play size={16} fill="currentColor"/></span>}
         </button>
         <span className="history-photo-caption">延时摄影</span>
        </div>
        <div className="history-content">
         <div className="history-title"><h2>{tl.name}</h2><span className="status positive"><span/>延时摄影</span></div>
         <p className="history-meta">{when(tl.created_at)} · {fmtBytes(tl.size)} · P1S SD 卡 /timelapse</p>
         <div className="history-links" onClick={e=>e.stopPropagation()}>
          {canPreview&&<button type="button" className="text-link history-action-link" onClick={()=>openVideoPreview(tl)}><Play size={15}/>在线预览视频</button>}
          <a className="text-link history-action-link" href={tl.download_url} download={tl.name}><Download size={15}/>下载原视频 ({fmtBytes(tl.size)})</a>
         </div>
        </div>
       </article>;
      })}
     </div>
    ):<div className="empty-state"><Film size={32}/><h3>暂无延时摄影记录</h3><p>P1S SD 卡 /timelapse 目录下的视频会自动显示在这里。</p></div>
   ):(
    shownItems.length?(
     <div className="history-list">
      {shownItems.map(r=>{
       const canDelete=deletableMap.has(r.id);
       const checked=selectedIds.has(r.id);
       return <article className={`history-record ${batchMode&&canDelete?'selectable':''} ${checked?'selected':''}`} key={r.id} onClick={batchMode&&canDelete?()=>toggleSelect(r.id):undefined}>
        {batchMode&&<button type="button" className="history-check-btn" disabled={!canDelete} aria-label={checked?'取消勾选':'勾选此条'} onClick={e=>{e.stopPropagation();toggleSelect(r.id)}}>{checked?<CheckSquare size={20}/>:<Square size={20}/>}</button>}
        <div className="history-photo">
         <div className="history-thumb-frame">
          {r.archive_photo_url
           ?<img src={r.archive_photo_url} alt={r.name} loading="lazy" onError={e=>{e.currentTarget.style.display='none'}}/>
           :<span className="history-thumb-fallback"><Printer size={24}/></span>}
         </div>
         <span className="history-photo-caption">{r.has_3mf?'3MF 预览':r.source==='p1s_live_mqtt'?'实时画面':'G-code'}</span>
        </div>
        <div className="history-content">
         <div className="history-title">
          <h2>{r.name}</h2>
          <span className={`status ${r.status==='completed'?'positive':['printing','paused'].includes(r.status)?'accent':['failed','unresolved'].includes(r.status)?'attention':''}`}>
           <span/>{states[r.status]||r.status}{r.progress!=null?` · ${r.progress}%`:''}
          </span>
         </div>
         <p className="history-meta">
          {when(r.started_at||r.created_at)}
          {r.duration_seconds?` · ${duration(r.duration_seconds)}`:''}
          {r.file_size?` · ${fmtBytes(r.total_sd_bytes||r.file_size)}`:''}
          {` · ${r.origin==='linked_project'?'工作台项目':'P1S SD 卡'}`}
         </p>
         <div className="history-details">
          <span className="history-tag">{r.has_3mf?'3MF 模型切片包':'G-code 缓存文件'}</span>
          {r.sibling_gcodes?.length>0&&<span className="history-tag">含配对缓存 {r.sibling_gcodes.length} 份</span>}
          {r.reported_weight_grams!=null&&<span className="history-tag">记录用料 {r.reported_weight_grams.toFixed(1)} g</span>}
         </div>
         <div className="history-links" onClick={e=>e.stopPropagation()}>
          {r.has_3mf&&r.download_url&&<a className="text-link history-action-link" href={bambuStudioHref(r.download_url)}><ExternalLink size={15}/>发送到 Bambu Studio</a>}
          {r.download_url&&<a className="text-link history-action-link" href={r.download_url} download={r.raw_filename}><Download size={15}/>下载原文件</a>}
          {r.project_id&&<button className="text-link history-action-link" onClick={()=>onNavigate(`projects/${r.project_id}`)}><FolderOpen size={15}/>{r.project_name}<ArrowUpRight size={15}/></button>}
         </div>
        </div>
       </article>;
      })}
     </div>
    ):<div className="empty-state"><Printer size={32}/><h3>{query||filter!=='all'?'没有符合筛选的记录':'暂未读到打印记录'}</h3><p>{query||filter!=='all'?'试试其他关键词，或切回全部打印。':(data?.message||'请在「设备」页连接局域网打印机后点击刷新。')}</p></div>
   )}

   {/* Pagination Controls */}
   {totalPages>1&&<nav className="history-pagination" aria-label="打印历史分页">
    <button type="button" className="button secondary history-page-btn" disabled={safePage<=1} onClick={()=>goToPage(safePage-1)}>
     <ChevronLeft size={16}/>上一页
    </button>
    <div className="history-page-nums">
     {pageNumbers.map((p,idx)=>p==='…'
      ?<span key={`el-${idx}`} className="history-page-ellipsis">…</span>
      :<button key={p} type="button" className={`history-page-num ${p===safePage?'active':''}`} aria-current={p===safePage?'page':undefined} onClick={()=>goToPage(p)}>{p}</button>)}
    </div>
    <button type="button" className="button secondary history-page-btn" disabled={safePage>=totalPages} onClick={()=>goToPage(safePage+1)}>
     下一页<ChevronRight size={16}/>
    </button>
   </nav>}
  </>}
  </>}

  {/* Inline Timelapse Video Preview Modal */}
  {previewTl&&<div className="modal-backdrop" onMouseDown={e=>e.target===e.currentTarget&&setPreviewTl(null)}>
   <section className="modal modal-wide history-video-modal" role="dialog" aria-modal="true" aria-label={`预览延时视频 ${previewTl.name}`}>
    <div className="modal-heading">
     <div>
      <h2>{previewTl.name}</h2>
      <p className="history-video-sub">{when(previewTl.created_at)} · {fmtBytes(previewTl.size)} · 1280×720 MJPG 延时摄影</p>
     </div>
     <button className="icon-button" type="button" aria-label="关闭" onClick={()=>setPreviewTl(null)}><X size={20}/></button>
    </div>

    <div className="history-video-stage">
     {previewTl.thumb_url&&(!videoReady||!videoPlaying)&&<img className="history-video-poster" src={previewTl.thumb_url} alt={previewTl.name}/>}
     {videoPlaying&&streamUrl&&<img
      key={`${previewTl.id}-${videoFps}-${videoNonce}`}
      className={`history-video-stream ${videoReady?'ready':''}`}
      src={streamUrl}
      alt={`${previewTl.name} 在线视频预览`}
      onLoad={()=>{setVideoReady(true);setVideoError('')}}
      onError={()=>{setVideoError('视频流读取中断或超时，请点击重播或直接下载原文件。')}}
     />}
     {videoPlaying&&!videoReady&&!videoError&&<div className="history-video-loading">正在从 P1S SD 卡流式读取视频首帧…</div>}
     {!videoPlaying&&<div className="history-video-paused-badge"><Pause size={20}/>已暂停</div>}
    </div>

    {videoError&&<p className="inline-error" role="alert" style={{marginTop:12}}>{videoError}</p>}

    <div className="history-video-controls">
     <div className="history-video-left">
      <button type="button" className="button primary" onClick={()=>{
       if(videoPlaying){setVideoPlaying(false)}else{setVideoReady(false);setVideoError('');setVideoPlaying(true);setVideoNonce(n=>n+1)}
      }}>
       {videoPlaying?<><Pause size={16}/>暂停</>:<><Play size={16}/>播放</>}
      </button>
      <button type="button" className="button secondary" onClick={()=>{setVideoReady(false);setVideoError('');setVideoPlaying(true);setVideoNonce(n=>n+1)}}>
       <RotateCcw size={15}/>重播
      </button>
      <div className="history-video-speeds" role="group" aria-label="播放速度">
       {VIDEO_SPEEDS.map(sp=><button
        key={sp.fps}
        type="button"
        className={videoFps===sp.fps?'active':''}
        onClick={()=>{setVideoFps(sp.fps);setVideoPlaying(true);setVideoReady(false);setVideoError('');setVideoNonce(n=>n+1)}}
       >{sp.label}</button>)}
      </div>
     </div>
     <a className="button secondary" href={previewTl.download_url} download={previewTl.name}>
      <Download size={16}/>下载原视频 ({fmtBytes(previewTl.size)})
     </a>
    </div>
    <p className="fine-print" style={{marginTop:10}}>
     首次预览边下边播（约 1–2 秒起播），播完后自动缓存至本地，二次重播与切换倍速即可全速流畅播放。
    </p>
   </section>
  </div>}

  {confirmOpen&&<div className="modal-backdrop" onMouseDown={e=>e.target===e.currentTarget&&!deleting&&setConfirmOpen(false)}>
   <section className="modal" role="dialog" aria-modal="true" aria-label="确认批量删除 SD 卡文件">
    <div className="modal-heading">
     <h2>确认删除 {selectedRecords.length} 条 SD 卡记录？</h2>
     <button className="icon-button" disabled={deleting} onClick={()=>setConfirmOpen(false)} aria-label="关闭"><X size={20}/></button>
    </div>
    <div className="history-confirm-warn">
     <AlertTriangle size={18}/>
     <p>将直接从 P1S 打印机 SD 卡永久删除所选文件（含同盘配对的 <code>.gcode</code> 缓存与延时缩略图），释放约 <strong>{fmtBytes(selectedBytes)||'少量'}</strong> 空间。此操作不可恢复。</p>
    </div>
    <ul className="history-confirm-list">
     {selectedRecords.slice(0,8).map(r=><li key={r.id}><span>{r.name}</span><small>{fmtBytes(r.size)}</small></li>)}
     {selectedRecords.length>8&&<li className="muted">……以及其余 {selectedRecords.length-8} 项</li>}
    </ul>
    <div className="history-confirm-actions">
     <button className="button secondary" disabled={deleting} onClick={()=>setConfirmOpen(false)}>取消</button>
     <button className="button danger" disabled={deleting} onClick={confirmBatchDelete}>
      <Trash2 size={16}/>{deleting?'正在从 SD 卡删除…':'确认永久删除'}
     </button>
    </div>
   </section>
  </div>}
 </section>;
}
