import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Alert, App as AntApp, Button, Card, ConfigProvider, Empty, Form, Input, InputNumber, Modal, Select, Space, Table, Tag, Upload } from 'antd';
import { AuditOutlined, BookOutlined, DatabaseOutlined, FileSearchOutlined, LogoutOutlined, PlusOutlined, TeamOutlined } from '@ant-design/icons';
import zhCN from 'antd/locale/zh_CN';
import './style.css';

type User = {id:string;email:string;role:string;tenant_admin:boolean;tenant_id:string;must_change_password:boolean};
type Review = {id:string;title:string;category:string;state:string;version:number;owner:string;scope:string;goal:string;error?:string;created_at:string;filename?:string;source?:string;sections?:Section[];findings?:Finding[];members:string[];prior_id?:string|null;batch_id?:string|null;analysis?:{demo?:boolean}};
type Section = {id:number;page?:number;text:string};
type Finding = {id:string;section:number;severity:string;category:string;quote:string;finding:string;recommendation:string;rationale:string;uncertainty:string;citations:{id:string;name:string;version:string;url?:string}[];decisions?:{status:string;note:string;by:string}[]};
type Usage = {month:string;reviews:number;review_reserved:number;pages:number;page_reserved:number;review_remaining?:number;page_remaining?:number;review_warning?:boolean;page_warning?:boolean;details:{kind:string;reserved:number;estimated:number;actual:number|null;tokens_in:number;tokens_out:number}[]};
type Tenant = {id:string;name:string;active:boolean;review_limit:number;page_limit:number;fee:number;payment:string;expires_at?:string;member_count:number;usage:Usage;plan_id?:string};
type Plan = {id:string;name:string;version:number;fee:number;review_limit:number;page_limit:number;active:boolean;created_at:string};
type Member = {id:string;email:string;active:boolean;tenant_admin:boolean;must_change_password:boolean};
type Rule = {id:string;name:string;version:string;content:string;active:boolean;tenant_id?:string;url?:string;source_filename?:string};
type Event = {id:number;action:string;target:string;actor:string;created_at:string;action_label:string;actor_label:string;target_label:string};
type Ledger = {id:string;name:string;period:string;reserved:number;units:number;estimated:number;actual:number|null;task_id?:string};
const labels:Record<string,string>={draft:'草稿',queued:'排队中',parsing:'解析中',generating:'生成中',ready:'待律师复核',reviewing:'复核中',completed:'已完成',parse_failed:'解析失败',generation_failed:'生成失败',cancelled:'已取消',deleting:'删除中',deleted:'已删除'};
const risks:Record<string,string>={high:'高风险',medium:'中风险',low:'低风险',info:'提示'};
const decisions:Record<string,string>={accepted:'采纳',modified:'修改后采纳',rejected:'驳回',pending:'待确认'};
const categories:Record<string,string>={nda:'保密协议（NDA）',purchase:'采购 / 服务合同'};
const busy = ['queued','parsing','generating','deleting'];
const apiRoot = '/api/v1';
type BatchItem = Pick<Review,'id'|'title'|'category'|'state'|'error'|'created_at'|'prior_id'> & {filename?:string};
type ReviewBatch = {id:string;state:string;created_at:string;errors:{filename:string;error:string;review_id?:string}[];items:BatchItem[]};
type CompareLine = {text:string;section:number;page?:number|null};
type CompareResult = {current_title:string;previous_title:string;change_count:number;changes:{kind:string;before:CompareLine[];after:CompareLine[];previous_findings:Finding[];current_findings:Finding[]}[]};
type TenantExport = {id:string;state:string;error?:string;created_at:string;expires_at:string};
type ClosureRequest = {id:string;tenant_id:string;tenant_name?:string;requester_email?:string;state:string;admin_note:string;created_at:string};
async function api<T>(path:string, method='GET', body?:unknown, extra?:HeadersInit):Promise<T> {
  const headers = new Headers(extra);
  if (body && !(body instanceof FormData)) headers.set('Content-Type','application/json');
  const response = await fetch(apiRoot+path,{method,headers,body:body instanceof FormData ? body : body ? JSON.stringify(body) : undefined});
  if (!response.ok) {
    const error = await response.json().catch(()=>({}));
    throw new Error(typeof error.detail==='string' ? error.detail : '请求失败，请检查填写内容或稍后重试');
  }
  return response.json();
}
function useAction(){
  const {message}=AntApp.useApp();
  const [loading,setLoading]=useState(false);
  return {loading, execute: async (work:()=>Promise<void>)=>{
    setLoading(true);
    try { await work(); } catch(e) { message.error((e as Error).message); } finally {setLoading(false);}
  }};
}
const fmt = (value:string) => new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
function Status({state}:{state:string}) {
  return <Tag color={state==='completed'?'green':state.endsWith('failed')?'red':busy.includes(state)?'processing':undefined}>{labels[state]||state}</Tag>;
}
function Brand(){return <div className="brand"><span className="seal">乾</span><div><strong>乾衍智法</strong><small>律所合同审查平台</small></div></div>;}

function Login({onLogin}:{onLogin:(user:User)=>void}) {
  const [kind,token] = location.hash.slice(1).split('/');
  const [resetComplete,setResetComplete]=useState(false);
  const resetting=kind==='reset' && Boolean(token) && !resetComplete;
  const action=useAction();
  return <main className="login"><section className="login-intro"><Brand/><div><h1>合同审查<br/>工作台</h1><p>支持保密协议与采购 / 服务合同的审查、复核和报告导出。</p></div></section>
    <section className="login-main"><Card variant="borderless" className="login-card">
    <h2>{resetting?'重置密码':'登录乾衍智法'}</h2>
    {kind==='invite'&&<Alert type="info" showIcon message="律所律师请使用邮箱和初始密码登录。"/>}
    <Form layout="vertical" onFinish={values=>action.execute(async()=>{
      if (resetting) {
        await api('/auth/accept-password-reset','POST',{token,password:values.password});
        history.replaceState(null,'',location.pathname); setResetComplete(true);
      } else {
        if(kind==='invite') history.replaceState(null,'',location.pathname);
        await api('/auth/login','POST',values); onLogin(await api<User>('/auth/me'));
      }
    })}>
      {!resetting && <Form.Item label="邮箱" name="email" rules={[{required:true,type:'email'}]}><Input autoComplete="username"/></Form.Item>}
      <Form.Item label={resetting?'设置密码（至少 6 位）':'密码'} name="password" rules={[{required:true,min:resetting?6:1,max:128,message:resetting?'密码至少 6 位':'请输入密码'}]}><Input.Password autoComplete={resetting?'new-password':'current-password'}/></Form.Item>
      <Button block type="primary" htmlType="submit" loading={action.loading}>{resetting?'确认':'登录'}</Button>
    </Form>
    <p className="muted">首次登录请使用管理员提供的邮箱和初始密码。忘记密码请联系平台管理员。</p></Card></section></main>;
}

function ChangeInitialPassword({user,onLogout}:{user:User;onLogout:()=>void}) {
  const action=useAction();
  const {message}=AntApp.useApp();
  return <main className="login-main"><Card className="login-card">
    <Brand/><h2 className="toolbar">修改初始密码</h2>
    <p className="muted">{user.email} · 修改后请用新密码重新登录。</p>
    <Form layout="vertical" onFinish={values=>action.execute(async()=>{
      await api('/auth/change-initial-password','POST',{password:values.password});
      message.success('密码已修改，请重新登录');
      onLogout();
    })}>
      <Form.Item label="新密码" name="password" rules={[{required:true,min:6,max:128,message:'请输入 6 至 128 个字符'}]}>
        <Input.Password autoComplete="new-password"/>
      </Form.Item>
      <Form.Item label="确认新密码" name="confirm" dependencies={['password']} rules={[
        {required:true,message:'请再次输入新密码'},
        ({getFieldValue})=>({validator:(_,value)=>value===getFieldValue('password')?Promise.resolve():Promise.reject(new Error('两次输入的密码不一致'))})
      ]}><Input.Password autoComplete="new-password"/></Form.Item>
      <Space><Button type="primary" htmlType="submit" loading={action.loading}>保存新密码</Button>
        <Button onClick={()=>void action.execute(async()=>{await api('/auth/logout','POST');onLogout();})}>退出</Button></Space>
    </Form>
  </Card></main>;
}

function NewReview({close,created,prior}:{close:()=>void;created:(id:string)=>void;prior?:Review}) {
  const [inputMode,setInputMode]=useState('file');
  const [file,setFile]=useState<File>();
  const [requestKey]=useState(()=>crypto.randomUUID());
  const action=useAction();
  return <Modal open title={prior?'审查新合同版本':'新建合同审查'} onCancel={close} footer={null} destroyOnHidden>
    <Form layout="vertical" initialValues={{category:prior?.category||'nda',title:prior?.title}} onFinish={values=>action.execute(async()=>{
      const data=new FormData();
      Object.entries(values).forEach(([key,value])=>{if(value!=null && (key!=='source'||inputMode==='paste')) data.set(key,String(value));});
      if(prior) data.set('prior_id',prior.id);
      if(inputMode==='file'){if(!file) throw new Error('请选择合同文件'); data.set('upload',file);}
      const result=await api<{id:string}>('/reviews','POST',data,{'Idempotency-Key':requestKey});
      created(result.id);
    })}>
      <Form.Item label="合同名称" name="title" rules={[{required:true,max:150}]}><Input/></Form.Item>
      <Form.Item label="合同类型" name="category"><Select options={Object.entries(categories).map(([value,label])=>({value,label}))}/></Form.Item>
      <Form.Item label="审查目标" name="goal"><Input placeholder="例如：以采购方身份审查"/></Form.Item>
      <Form.Item label="对方主体" name="counterparty"><Input/></Form.Item>
      <Form.Item label="业务背景" name="background"><Input.TextArea rows={2}/></Form.Item>
      <Form.Item label="材料来源"><Select value={inputMode} onChange={setInputMode} options={[{value:'file',label:'上传文档'},{value:'paste',label:'粘贴关键条款'}]}/></Form.Item>
      {inputMode==='file'?<Form.Item label="合同文件" extra="文字版 PDF 或 DOCX · 50 MB 以内 · 暂不支持扫描件"><input type="file" accept=".pdf,.docx" onChange={e=>setFile(e.target.files?.[0])}/></Form.Item>:
      <Form.Item label="关键条款" name="source" rules={[{required:true}]}><Input.TextArea rows={7} maxLength={120000}/></Form.Item>}
      <Button type="primary" htmlType="submit" loading={action.loading}>保存草稿</Button>
    </Form></Modal>;
}

function FindingCard({finding,editable,onChoose,onLocate}:{finding:Finding;editable:boolean;onChoose:(id:string,status:string,note:string)=>void;onLocate:()=>void}) {
  const last=finding.decisions?.at(-1);
  return <Card size="small" className="finding" title={<Space><Tag color={finding.severity==='high'?'red':finding.severity==='medium'?'orange':'blue'}>{risks[finding.severity]}</Tag>{finding.category}</Space>}
      extra={<Button type="link" onClick={onLocate}>定位原文</Button>}>
    <blockquote>{finding.quote}</blockquote><p>{finding.finding}</p><p><strong>建议修改</strong> {finding.recommendation}</p><p>{finding.rationale}</p>
    {finding.uncertainty&&<p className="muted">需核实：{finding.uncertainty}</p>}
    <div className="citations">{finding.citations.length?finding.citations.map(c=><div key={c.id}>{c.url?<a href={c.url} target="_blank" rel="noreferrer">{c.name} {c.version}</a>:<span>{c.name} {c.version} · {c.id}</span>}</div>):'未找到可引用依据'}</div>
    {last&&<p><Tag>{decisions[last.status]}</Tag>{last.note}</p>}
    {editable&&<Form initialValues={{status:last?.status||'accepted',note:last?.note||''}} onFinish={v=>onChoose(finding.id,v.status,v.note)} layout="vertical">
      <Form.Item name="status"><Select options={Object.entries(decisions).map(([value,label])=>({value,label}))}/></Form.Item>
      <Form.Item name="note"><Input.TextArea placeholder="律师意见或修改稿" rows={2}/></Form.Item>
      <Button htmlType="submit">保存决定</Button>
    </Form>}
  </Card>;
}

function VersionCompare({reviewId,onClose}:{reviewId:string;onClose:()=>void}) {
  const [result,setResult]=useState<CompareResult>();
  const [error,setError]=useState('');
  useEffect(()=>{api<CompareResult>('/reviews/'+reviewId+'/compare').then(setResult).catch(e=>setError((e as Error).message));},[reviewId]);
  const kindLabel:Record<string,string>={added:'新增',deleted:'删除',modified:'修改'};
  return <Modal open title="合同版本对比" onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>} width={900}>
    {error?<Alert type="warning" showIcon message={error}/>:!result?<p>正在对比版本…</p>:<>
      <p className="muted">上一版本：{result.previous_title}　→　当前版本：{result.current_title}　·　{result.change_count} 处变更</p>
      {result.changes.length?result.changes.map((change,index)=><Card key={index} size="small" title={<Tag color={change.kind==='added'?'green':change.kind==='deleted'?'red':'orange'}>{kindLabel[change.kind]||change.kind}</Tag>} className="toolbar">
        {change.before.length>0&&<div className="segment"><small>上一版本</small><p>{change.before.map(x=>x.text).join('\n')}</p></div>}
        {change.after.length>0&&<div className="segment"><small>当前版本</small><p>{change.after.map(x=>x.text).join('\n')}</p></div>}
        {(change.previous_findings.length>0||change.current_findings.length>0)&&<p className="muted">关联审查项：上一版本 {change.previous_findings.length} 条，当前版本 {change.current_findings.length} 条</p>}
      </Card>):<Empty description="未发现文本差异"/>}
    </>}
  </Modal>;
}

function Workspace({id,user,onBack,onNew}:{id:string;user:User;onBack:()=>void;onNew:(prior:Review)=>void}) {
  const [item,setItem]=useState<Review>();
  const [members,setMembers]=useState<Member[]>([]);
  const [selected,setSelected]=useState<string>();
  const [located,setLocated]=useState<number>();
  const [deleteOpen,setDeleteOpen]=useState(false);
  const [compareOpen,setCompareOpen]=useState(false);
  const action=useAction();
  const path='/reviews/'+id;
  const refresh=async()=>setItem(await api<Review>(path));
  useEffect(()=>{setItem(undefined); void action.execute(refresh); api<Member[]>('/members').then(setMembers).catch(()=>{});},[id]);
  useEffect(()=>{
    if(!item||!busy.includes(item.state)) return;
    const timer=window.setInterval(()=>{void refresh().catch(()=>{});},1500);
    return ()=>clearInterval(timer);
  },[id,item?.state]);
  if(!item) return <Button onClick={onBack}>返回工作台</Button>;
  const run=(method:string,endpoint:string,body?:unknown)=>action.execute(async()=>{await api(endpoint,method,body); await refresh();});
  const editable=['ready','reviewing'].includes(item.state);
  const own=item.owner===user.id;
  async function getReport(format:string) {
    const report=await api<{id:string}>(path+'/exports','POST',{format});
    for(let attempt=0;attempt<45;attempt++){
      const result=await api<{state:string}>('/exports/'+report.id);
      if(result.state==='ready'){location.href=apiRoot+'/exports/'+report.id+'?download=true';return;}
      if(result.state==='failed') throw new Error('报告生成失败，可重新导出');
      await new Promise(resolve=>setTimeout(resolve,1000));
    }
    throw new Error('报告仍在生成，请稍后再次点击导出');
  }
  return <><Button type="text" onClick={onBack}>← 返回工作台</Button>
    <header className="page-head"><div><p className="eyebrow">审查工作区</p><h1>{item.title||'合同审查任务'}</h1><Space><Status state={item.state}/><span>{categories[item.category]} {item.scope}</span></Space></div></header>
    {item.error&&<Alert type="warning" showIcon message={item.error}/>}
    {item.analysis?.demo&&<Alert type="info" showIcon message="当前为模拟审查结果，仅用于演示复核和报告流程。"/>}
    {!['deleting','deleted'].includes(item.state)&&<Card size="small" className="toolbar">
      <Space wrap>
      {own&&['draft','parse_failed','generation_failed'].includes(item.state)&&<Button type="primary" loading={action.loading} onClick={()=>void run('POST',path+(item.state==='draft'?'/submit':'/retry'))}>{item.state==='draft'?'开始审查':'重试'}</Button>}
      {own&&['draft','queued','parsing','generating','parse_failed','generation_failed'].includes(item.state)&&<Button onClick={()=>void run('POST',path+'/cancel')}>取消任务</Button>}
      {editable&&<Button type="primary" onClick={()=>void run('POST',path+'/complete',{version:item.version})}>完成复核</Button>}
      {item.state==='completed'&&['docx','pdf'].map(format=><Button key={format} loading={action.loading} onClick={()=>void action.execute(()=>getReport(format))}>导出 {format.toUpperCase()}</Button>)}
      {own&&item.state==='completed'&&<Button onClick={()=>onNew(item)}>审查新版本</Button>}
      {item.prior_id&&<Button onClick={()=>setCompareOpen(true)}>对比上一版本</Button>}
      {item.filename&&<Button href={apiRoot+path+'/original'}>下载原合同</Button>}
      {own&&<Button danger onClick={()=>setDeleteOpen(true)}>删除工作区</Button>}
      </Space>
      {own&&<div className="share"><Select placeholder="选择本所复核律师" value={selected} onChange={setSelected} style={{minWidth:230}} options={members.filter(m=>m.active&&m.id!==user.id).map(m=>({value:m.id,label:m.email}))}/>
      <Button disabled={!selected} onClick={()=>void run('POST',path+'/members/'+selected)}>加入复核</Button>
      {item.members?.map(m=><Tag key={m} closable onClose={e=>{e.preventDefault();void run('DELETE',path+'/members/'+m);}}>{members.find(x=>x.id===m)?.email||m}</Tag>)}</div>}
    </Card>}
    {['deleting','deleted'].includes(item.state)?<Empty description={labels[item.state]}/>:<div className="review-grid">
      <Card title="合同原文" className="source"><div className="scrollpane">
        {item.sections?.length?item.sections.map(s=><div key={s.id} id={'segment-'+s.id} className={'segment '+(s.id===located?'highlight':'')}><small>片段 {s.id}{s.page!=null?' · 页码 '+s.page:''}</small><p>{s.text}</p></div>):item.source?<p className="segment">{item.source}</p>:<Empty description="解析后显示合同正文"/>}
      </div></Card>
      <Card title="风险建议" className="findings"><div className="scrollpane">
        {item.findings?.length?item.findings.map(f=><FindingCard key={f.id} finding={f} editable={editable}
          onChoose={(fid,status,note)=>void run('POST',path+'/findings/'+fid+'/decision',{status,note,version:item.version})}
          onLocate={()=>{setLocated(f.section);document.getElementById('segment-'+f.section)?.scrollIntoView({block:'nearest',behavior:'smooth'});}}/>):
          <Empty description={editable||item.state==='completed'?'未生成风险建议':'审查完成后显示风险建议'}/>}
      </div></Card>
    </div>}
    {own&&<Modal open={deleteOpen} title="删除该合同工作区？" okText="确认删除" cancelText="取消"
      okButtonProps={{danger:true,loading:action.loading}} onCancel={()=>setDeleteOpen(false)}
      onOk={()=>void action.execute(async()=>{await api('/workspaces/'+id,'DELETE');setDeleteOpen(false);await refresh();})}>
      原文件、审查结果和报告将在删除后无法访问。
    </Modal>}
    {compareOpen&&<VersionCompare reviewId={id} onClose={()=>setCompareOpen(false)}/>}
  </>;
}

function BatchUpload({close,created}:{close:()=>void;created:()=>void}) {
  const [files,setFiles]=useState<File[]>([]);
  const action=useAction();
  const [form]=Form.useForm();
  const {message}=AntApp.useApp();
  return <Modal open title="批量上传合同" onCancel={close} footer={null} destroyOnHidden>
    <Alert type="info" showIcon message="每批最多 10 份文字版 PDF 或 DOCX。系统为每份合同分别创建任务并计量；个别文件失败不影响其他文件。" className="toolbar"/>
    <Form form={form} layout="vertical" initialValues={{category:'nda'}} onFinish={values=>action.execute(async()=>{
      if(!files.length)throw new Error('请至少选择一份合同');
      const body=new FormData();files.forEach(file=>body.append('uploads',file));
      body.set('category',values.category);body.set('goal',values.goal||'');body.set('counterparty',values.counterparty||'');body.set('background',values.background||'');
      const result=await api<ReviewBatch>('/review-batches','POST',body,{'Idempotency-Key':crypto.randomUUID()});
      created();close();
      if(result.errors.length)message.warning(`批次已创建，${result.errors.length} 个文件未能提交，请查看批次详情`);
      else message.success(`已创建 ${result.items.length} 个合同任务`);
    })}>
      <Form.Item label="合同类型" name="category"><Select options={Object.entries(categories).map(([value,label])=>({value,label}))}/></Form.Item>
      <Form.Item label="审查目标" name="goal"><Input placeholder="例如：以采购方身份审查"/></Form.Item>
      <Form.Item label="对方主体" name="counterparty"><Input/></Form.Item>
      <Form.Item label="业务背景" name="background"><Input.TextArea rows={2}/></Form.Item>
      <Form.Item label="合同文件"><input type="file" multiple accept=".pdf,.docx" onChange={e=>setFiles(Array.from(e.target.files||[]))}/>{files.length>0&&<p className="muted">已选择 {files.length} 份：{files.map(file=>file.name).join('、')}</p>}</Form.Item>
      <Button type="primary" htmlType="submit" loading={action.loading}>创建批量任务</Button>
    </Form>
  </Modal>;
}

function BatchList({refreshKey,onOpen}:{refreshKey:number;onOpen:(id:string)=>void}) {
  const [items,setItems]=useState<ReviewBatch[]>([]);
  const action=useAction();
  const refresh=async()=>setItems(await api<ReviewBatch[]>('/review-batches'));
  useEffect(()=>{void action.execute(refresh);},[refreshKey]);
  const stateLabels:Record<string,string>={processing:'处理中',partial_failed:'部分失败',failed:'失败',completed:'全部完成',ready_for_review:'待复核',empty:'无有效文件'};
  return <Card className="table-wrap toolbar" title="最近批量任务" extra={<Button type="link" onClick={()=>void action.execute(refresh)}>刷新</Button>}>
    <Table rowKey="id" size="small" pagination={false} dataSource={items} expandable={{expandedRowRender:batch=><Table rowKey="id" size="small" pagination={false} dataSource={batch.items} columns={[
      {title:'文件',render:(_,item)=><Space>{item.filename||item.title}{item.error&&<Tag color="red">{item.error}</Tag>}</Space>},
      {title:'任务状态',render:(_,item)=><Status state={item.state}/>},
      {title:'操作',render:(_,item)=><Button type="link" onClick={()=>onOpen(item.id)}>打开任务</Button>}
    ]}/>}}
      columns={[{title:'批次',dataIndex:'id',render:(value:string)=><span>{value.slice(0,8)}</span>},
        {title:'状态',render:(_,item)=><Tag color={item.state==='partial_failed'||item.state==='failed'?'orange':'blue'}>{stateLabels[item.state]||item.state}</Tag>},
        {title:'合同数',render:(_,item)=>item.items.length+item.errors.filter(error=>!error.review_id).length},
        {title:'创建时间',render:(_,item)=>fmt(item.created_at)}]}/>
    {items.some(item=>item.errors.length>0)&&<p className="muted small-text">失败文件会显示在展开详情中；可进入已创建的任务单独重试。</p>}
  </Card>;
}

function TenantData(){
  const [tenantName,setTenantName]=useState('');
  const [items,setItems]=useState<TenantExport[]>([]);
  const [closures,setClosures]=useState<ClosureRequest[]>([]);
  const [closureOpen,setClosureOpen]=useState(false);
  const [form]=Form.useForm();
  const [closureForm]=Form.useForm();
  const action=useAction();
  const {message}=AntApp.useApp();
  const refresh=async()=>{
    const [quota,exports,requests]=await Promise.all([api<{name:string}>('/quota'),api<TenantExport[]>('/tenant/data-exports'),api<ClosureRequest[]>('/tenant/closure-requests')]);
    setTenantName(quota.name);setItems(exports);setClosures(requests);
  };
  useEffect(()=>{void action.execute(refresh);},[]);
  const stateLabels:Record<string,string>={queued:'生成中',ready:'可下载',failed:'生成失败',expired:'已过期'};
  return <><div className="page-head"><div><p className="eyebrow">组织管理</p><h1>数据导出</h1></div></div>
    <Card title="申请律所数据导出" className="toolbar">
      <Alert type="info" showIcon message="导出包括成员、工作区元数据、合同原件与解析/审查结果、报告、律所规则、用量和操作审计。下载链接仅通过登录后的管理页面提供，有效期 24 小时。" className="toolbar"/>
      <Form form={form} layout="vertical" onFinish={values=>action.execute(async()=>{
        const item=await api<{id:string;state:string}>('/tenant/data-exports','POST',values);
        message.success(item.state==='ready'?'已有可下载的数据包':'已提交导出任务');
        await refresh();
      })}>
        <Form.Item label="确认律所名称" name="confirm_tenant_name" rules={[{required:true,message:'请输入律所名称'}]}><Input placeholder={tenantName||'律所名称'}/></Form.Item>
        <Form.Item label="再次输入当前账号密码" name="password" rules={[{required:true,message:'请输入密码'}]}><Input.Password autoComplete="current-password"/></Form.Item>
        <Space><Button type="primary" htmlType="submit" loading={action.loading}>申请导出</Button><Button onClick={()=>void action.execute(refresh)}>刷新状态</Button></Space>
      </Form>
    </Card>
    <Card title="导出记录" className="table-wrap"><Table rowKey="id" dataSource={items} pagination={false} columns={[
      {title:'编号',dataIndex:'id',render:(id:string)=><code>{id.slice(0,8)}</code>},
      {title:'状态',render:(_,item)=><Tag color={item.state==='ready'?'green':item.state==='failed'?'red':'blue'}>{stateLabels[item.state]||item.state}</Tag>},
      {title:'申请时间',render:(_,item)=>fmt(item.created_at)},
      {title:'有效期至',render:(_,item)=>fmt(item.expires_at)},
      {title:'操作',render:(_,item)=>item.state==='ready'?<Button type="link" href={apiRoot+'/tenant/data-exports/'+item.id+'/download'}>下载数据包</Button>:item.error||'—'}
    ]}/></Card>
    <Card title="律所注销申请" className="toolbar" extra={<Button danger onClick={()=>setClosureOpen(true)}>申请注销</Button>}>
      <Alert type="warning" showIcon message="提交后由平台管理员审核；批准后将停用律所账号并启动合同数据删除流程。请先下载需要留存的数据。"/>
      <Table rowKey="id" dataSource={closures} pagination={false} columns={[
        {title:'申请时间',render:(_,item)=>fmt(item.created_at)},
        {title:'状态',render:(_,item)=><Tag color={item.state==='requested'?'orange':item.state==='approved'?'red':'default'}>{item.state==='requested'?'待平台审核':item.state==='approved'?'已批准并开始删除':'已驳回'}</Tag>},
        {title:'平台说明',dataIndex:'admin_note'}
      ]}/>
    </Card>
    <Modal open={closureOpen} title="申请注销律所" okText="提交申请" cancelText="取消" confirmLoading={action.loading}
      onCancel={()=>setClosureOpen(false)} onOk={()=>closureForm.submit()}>
      <p>请确认律所名称并再次输入当前密码。提交后等待平台管理员审核，批准后会立即停用账号。</p>
      <Form form={closureForm} layout="vertical" onFinish={values=>action.execute(async()=>{
        await api('/tenant/closure-requests','POST',values);setClosureOpen(false);closureForm.resetFields();message.success('注销申请已提交');await refresh();
      })}>
        <Form.Item label="律所名称" name="confirm_tenant_name" rules={[{required:true,message:'请输入律所名称'}]}><Input placeholder={tenantName}/></Form.Item>
        <Form.Item label="当前账号密码" name="password" rules={[{required:true,message:'请输入密码'}]}><Input.Password autoComplete="current-password"/></Form.Item>
      </Form>
    </Modal>
  </>;
}

function ClosureRequests(){
  const [items,setItems]=useState<ClosureRequest[]>([]);
  const action=useAction();
  const {message}=AntApp.useApp();
  const refresh=async()=>setItems(await api<ClosureRequest[]>('/admin/tenant-closure-requests'));
  useEffect(()=>{void action.execute(refresh);},[]);
  async function resolve(item:ClosureRequest,approve:boolean){
    Modal.confirm({title:approve?`批准“${item.tenant_name}”注销？`:`驳回“${item.tenant_name}”注销申请？`,
      content:approve?'批准后会停用该律所，并为其合同工作区启动删除任务。':'申请将标记为驳回，律所保持可用。',
      okText:approve?'批准并停用':'确认驳回',cancelText:'取消',okButtonProps:approve?{danger:true}:undefined,
      onOk:async()=>{await api('/admin/tenant-closure-requests/'+item.id+'/resolve','POST',{approve,admin_note:''});message.success(approve?'已批准注销并启动清理':'已驳回申请');await refresh();}
    });
  }
  return <><div className="page-head"><div><p className="eyebrow">平台管理</p><h1>注销申请</h1></div><Button onClick={()=>void action.execute(refresh)}>刷新</Button></div>
    <Card className="table-wrap"><Table rowKey="id" dataSource={items} pagination={false} columns={[
      {title:'律所',dataIndex:'tenant_name'},{title:'申请人',dataIndex:'requester_email'},
      {title:'申请时间',render:(_,item)=>fmt(item.created_at)},
      {title:'操作',render:(_,item)=><Space><Button danger onClick={()=>resolve(item,true)}>批准并停用</Button><Button onClick={()=>resolve(item,false)}>驳回</Button></Space>}
    ]}/></Card>
  </>;
}

function Plans(){
  const [items,setItems]=useState<Plan[]>([]);
  const [form]=Form.useForm();
  const action=useAction();
  const refresh=async()=>setItems(await api<Plan[]>('/admin/plans'));
  useEffect(()=>{void action.execute(refresh);},[]);
  return <><div className="page-head"><div><p className="eyebrow">平台管理</p><h1>套餐管理</h1></div></div>
    <Card title="创建套餐版本" className="toolbar"><Form form={form} layout="inline" initialValues={{version:1,fee:500,review_limit:50,page_limit:400}} onFinish={values=>action.execute(async()=>{
      await api('/admin/plans','POST',values);form.resetFields();await refresh();
    })}>
      <Form.Item name="name" rules={[{required:true,message:'请输入套餐名称'}]}><Input placeholder="套餐名称"/></Form.Item>
      <Form.Item name="version" rules={[{required:true}]}><InputNumber min={1} precision={0} placeholder="版本"/></Form.Item>
      <Form.Item name="fee" rules={[{required:true}]}><InputNumber min={0} placeholder="月费（元）"/></Form.Item>
      <Form.Item name="review_limit" rules={[{required:true}]}><InputNumber min={0} max={1000} placeholder="月审查份数"/></Form.Item>
      <Form.Item name="page_limit" rules={[{required:true}]}><InputNumber min={0} max={2400} placeholder="月解析页数"/></Form.Item>
      <Button type="primary" htmlType="submit" loading={action.loading}>保存新版本</Button>
    </Form><p className="muted">已发布版本不可修改权益；调整价格或额度时请创建更高版本。</p></Card>
    <Card title="套餐版本" className="table-wrap"><Table rowKey="id" dataSource={items} columns={[
      {title:'套餐',dataIndex:'name'},{title:'版本',dataIndex:'version'},
      {title:'月费',render:(_,item)=>`¥${item.fee}`},{title:'审查额度',dataIndex:'review_limit'},
      {title:'解析页额度',dataIndex:'page_limit'},
      {title:'状态',render:(_,item)=>item.active?<Tag color="green">可分配</Tag>:<Tag>已停用</Tag>},
      {title:'操作',render:(_,item)=><Button onClick={()=>void action.execute(async()=>{await api('/admin/plans/'+item.id,'PATCH',{active:!item.active});await refresh();})}>{item.active?'停用':'启用'}</Button>}
    ]}/></Card>
  </>;
}


function LinkBox({link}:{link:string}) {
  const {message}=AntApp.useApp();
  return <div className="link-box"><Input readOnly value={link}/><Button onClick={()=>void navigator.clipboard.writeText(link).then(()=>message.success('已复制'))}>复制</Button></div>;
}

function Firms(){
  const [items,setItems]=useState<Tenant[]>([]);
  const [plans,setPlans]=useState<Plan[]>([]);
  const [expanded,setExpanded]=useState<Tenant>();
  const [members,setMembers]=useState<Member[]>([]);
  const [editing,setEditing]=useState<Tenant>();
  const [deleting,setDeleting]=useState<Tenant>();
  const [link,setLink]=useState('');
  const [form]=Form.useForm();
  const {message}=AntApp.useApp();
  const action=useAction();
  const refresh=async()=>{const [tenants,planRows]=await Promise.all([api<Tenant[]>('/admin/tenants'),api<Plan[]>('/admin/plans')]);setItems(tenants);setPlans(planRows);};
  useEffect(()=>{void action.execute(refresh);},[]);
  return <><div className="page-head"><div><p className="eyebrow">平台管理</p><h1>试点律所</h1></div></div>
  <Card title="开通律所" className="toolbar"><Form form={form} layout="inline" onFinish={v=>action.execute(async()=>{
    const result=await api<{member:Member}>('/admin/tenants','POST',v);
    form.resetFields();
    message.success('律所和首位律师账号已开通：'+result.member.email);
    await refresh();
  })}>
    <Form.Item name="name" rules={[{required:true,message:'请输入律所名称'}]}><Input placeholder="律所名称"/></Form.Item>
    <Form.Item name="email" rules={[{required:true,type:'email',message:'请输入有效的首位律师邮箱'}]}><Input placeholder="首位律师邮箱"/></Form.Item>
    <Button type="primary" htmlType="submit" loading={action.loading}>开通律所</Button>
  </Form><p className="muted">首位律师使用此邮箱和初始密码 123456 登录，首次登录必须修改密码。</p>
  {link&&<div className="toolbar"><LinkBox link={link}/></div>}</Card>
  <Card className="table-wrap"><Table rowKey="id" dataSource={items} columns={[
    {title:'律所',dataIndex:'name'},{title:'状态',render:(_,t)=>t.active?<Tag color="green">已开通</Tag>:<Tag>已暂停</Tag>},
    {title:'成员',dataIndex:'member_count'},{title:'审查',render:(_,t)=>t.usage.reviews+' / '+t.review_limit},
    {title:'解析页',render:(_,t)=>{const reserved=t.usage.details.find(x=>x.kind==='parse')?.reserved||0;return t.usage.pages+' / '+t.page_limit+'（预占 '+reserved+'）';}},
    {title:'解析服务',render:()=> '本地 MinerU（无供应商页费）'},
    {title:'操作',render:(_,t)=><Space><Button type="link" onClick={()=>setEditing(t)}>设置</Button><Button type="link" onClick={()=>void action.execute(async()=>{setMembers(await api<Member[]>('/admin/tenants/'+t.id+'/members'));setExpanded(t);})}>成员</Button><Button type="link" danger onClick={()=>setDeleting(t)}>删除</Button></Space>}
  ]}/></Card>
  {deleting&&<Modal open title={'删除律所“'+deleting.name+'”？'} okText="确认删除" cancelText="取消" okButtonProps={{danger:true,loading:action.loading}} onCancel={()=>setDeleting(undefined)} onOk={()=>void action.execute(async()=>{await api('/admin/tenants/'+deleting.id,'DELETE');setDeleting(undefined);message.success('律所已删除');await refresh();})}>
    <p>该律所将立即从列表移除，所有成员无法继续登录。</p><p>合同原件和报告将提交删除任务，在线数据目标 24 小时内清理；费用与审计记录保留。</p>
  </Modal>}
  {editing&&<Modal open title={'试点配置 · '+editing.name} onCancel={()=>setEditing(undefined)} footer={null}><Form key={editing.id+String(editing.plan_id||'')} layout="vertical" initialValues={editing} onFinish={v=>action.execute(async()=>{
  const {plan_id,...tenantValues}=v;
  if(plan_id&&plan_id!==editing.plan_id){
    const plan=plans.find(item=>item.id===plan_id);if(!plan)throw new Error('套餐不存在或已停用');
    await api('/admin/tenants/'+editing.id+'/subscription','POST',{plan_id,period_start:new Date().toISOString().slice(0,10),period_end:tenantValues.expires_at||null});
    tenantValues.fee=plan.fee;tenantValues.review_limit=plan.review_limit;tenantValues.page_limit=plan.page_limit;
  }
  await api('/admin/tenants/'+editing.id,'PATCH',{...tenantValues,expires_at:tenantValues.expires_at||null});setEditing(undefined);await refresh();
  })}>
  <Form.Item name="plan_id" label="套餐版本"><Select placeholder="保持当前试点配置" options={plans.filter(plan=>plan.active).map(plan=>({value:plan.id,label:`${plan.name} v${plan.version} · ¥${plan.fee}`}))}/></Form.Item>
  <Form.Item name="active" label="状态"><Select options={[{value:true,label:'开通'},{value:false,label:'暂停'}]}/></Form.Item>
  <Form.Item name="review_limit" label="月审查份数"><InputNumber min={0} max={1000}/></Form.Item>
  <Form.Item name="page_limit" label="月解析页数"><InputNumber min={0} max={2400}/></Form.Item>
  <Form.Item name="fee" label="月费（元）"><InputNumber min={0}/></Form.Item>
  <Form.Item name="payment" label="收款 / 开票状态"><Input/></Form.Item>
  <Form.Item name="expires_at" label="到期日"><Input type="date"/></Form.Item>
  <Button type="primary" htmlType="submit" loading={action.loading}>保存</Button></Form></Modal>}
  {expanded&&<Modal open title={expanded.name+' · 成员'} onCancel={()=>setExpanded(undefined)} footer={null}>
  {!members.some(m=>m.tenant_admin)&&<Form layout="inline" onFinish={v=>action.execute(async()=>{
    await api('/admin/tenants/'+expanded.id+'/first-lawyer','POST',v);
    setMembers(await api<Member[]>('/admin/tenants/'+expanded.id+'/members'));
    await refresh();
    message.success('首位律师账号已开通');
  })}><Form.Item name="email" rules={[{required:true,type:'email',message:'请输入有效的邮箱'}]}><Input placeholder="首位律师邮箱"/></Form.Item>
  <Button htmlType="submit" loading={action.loading}>开通首位律师</Button></Form>}
  <Table rowKey="id" dataSource={members} pagination={false} columns={[
    {title:'邮箱',dataIndex:'email'},{title:'状态',render:(_,m)=>!m.active?'已停用':m.must_change_password?'待修改初始密码':'已启用'},
    {title:'操作',render:(_,m)=><Button disabled={!m.active} onClick={()=>void action.execute(async()=>{setLink((await api<{link:string}>('/admin/users/'+m.id+'/password-reset-link','POST')).link);setExpanded(undefined);})}>生成重置链接</Button>}]}/></Modal>}
  </>;
}

function Team({user}:{user:User}){
  const [members,setMembers]=useState<Member[]>([]);
  const [form]=Form.useForm();
  const {message}=AntApp.useApp();
  const action=useAction();
  const refresh=async()=>setMembers(await api<Member[]>('/members'));
  useEffect(()=>{void action.execute(refresh);},[]);
  return <><div className="page-head"><h1>律所成员</h1></div>
  <Card title="添加成员" className="toolbar"><Form form={form} layout="inline" onFinish={v=>action.execute(async()=>{
    await api('/members','POST',v);form.resetFields();message.success('律师账号已开通');await refresh();
  })}>
  <Form.Item name="email" rules={[{required:true,type:'email',message:'请输入有效的邮箱'}]}><Input placeholder="律师邮箱"/></Form.Item><Button htmlType="submit" type="primary" loading={action.loading}>开通账号</Button></Form>
  <p className="muted">新成员的初始密码为 123456，首次登录必须修改。</p></Card>
  <Card className="toolbar" title="已开通成员"><Table rowKey="id" dataSource={members} columns={[
    {title:'邮箱',dataIndex:'email'},{title:'权限',render:(_,m)=>m.tenant_admin?'律所管理':'律师'},
    {title:'状态',render:(_,m)=>!m.active?'已停用':m.must_change_password?'待修改初始密码':'已启用'},
    {title:'操作',render:(_,m)=><Button disabled={m.id===user.id} onClick={()=>void action.execute(async()=>{await api('/members/'+m.id,'PATCH',{active:!m.active});await refresh();})}>{m.active?'停用':'启用'}</Button>}
  ]}/></Card></>;
}

function Rules({manage}:{manage:boolean}){
  const [items,setItems]=useState<Rule[]>([]);
  const [sourceFile,setSourceFile]=useState<File|null>(null);
  const action=useAction();
  const refresh=async()=>setItems(await api<Rule[]>('/knowledge-sources'));
  useEffect(()=>{void action.execute(refresh);},[]);
  return <><div className="page-head"><h1>知识与审查规则</h1></div>
  {manage&&<Card title="添加律所规则" className="toolbar"><Form layout="vertical" initialValues={{category:'all',version:'1'}} onFinish={v=>action.execute(async()=>{await api('/rule-sets','POST',v);await refresh();})}>
  <Form.Item name="name" label="规则名称" rules={[{required:true}]}><Input/></Form.Item>
  <Space wrap><Form.Item name="version" label="版本"><Input/></Form.Item><Form.Item name="category" label="适用合同"><Select style={{minWidth:170}} options={[{value:'all',label:'所有合同'},...Object.entries(categories).map(([value,label])=>({value,label}))]}/></Form.Item></Space>
  <Form.Item name="content" label="规则内容" rules={[{required:true}]}><Input.TextArea rows={4}/></Form.Item>
  <Form.Item name="authorized" label="授权确认" rules={[{required:true}]}><Select options={[{value:true,label:'已获授权上传和处理此规则'}]}/></Form.Item>
  <Button htmlType="submit" type="primary" loading={action.loading}>保存规则</Button></Form>
  <div className="rule-upload"><h3>从 PDF / DOCX 导入规则</h3><p>仅接受 50 MB 以内的可复制文本文件；扫描件会被拒绝。原文件与提取文本仅保存在本律所。</p>
  <Form layout="vertical" initialValues={{category:'all',version:'1',authorized:true}} onFinish={v=>action.execute(async()=>{
    if(!sourceFile)throw new Error('请选择规则文件');
    const body=new FormData();body.set('name',v.name);body.set('version',v.version);body.set('category',v.category);body.set('authorized','true');body.set('file',sourceFile);
    await api('/rule-sets/upload','POST',body);setSourceFile(null);await refresh();
  })}>
  <Form.Item name="name" label="规则名称" rules={[{required:true}]}><Input/></Form.Item>
  <Space wrap><Form.Item name="version" label="版本"><Input/></Form.Item><Form.Item name="category" label="适用合同"><Select style={{minWidth:170}} options={[{value:'all',label:'所有合同'},...Object.entries(categories).map(([value,label])=>({value,label}))]}/></Form.Item></Space>
  <Form.Item label="规则文件" required><Upload accept=".pdf,.docx" maxCount={1} fileList={sourceFile?[{uid:'rule-source',name:sourceFile.name,status:'done'}]:[]} beforeUpload={file=>{setSourceFile(file);return false;}} onRemove={()=>{setSourceFile(null);return true;}}><Button>选择 PDF / DOCX</Button></Upload></Form.Item>
  <Form.Item name="authorized" label="授权确认" rules={[{required:true}]}><Select options={[{value:true,label:'已获授权上传和处理此规则'}]}/></Form.Item>
  <Button htmlType="submit" type="primary" loading={action.loading}>上传并保存</Button></Form></div></Card>}
  <div className="stack">{items.length?items.map(r=><Card key={r.id} title={r.name} extra={<Space>
    <Tag>{r.tenant_id?'律所规则':'官方资料'} · {r.version}</Tag><Tag color={r.active?'green':undefined}>{r.active?'有效':'已停用 / 失效'}</Tag>
    {r.url&&<Button type="link" href={r.url} target="_blank" rel="noreferrer">官方原文</Button>}
    {r.source_filename&&<Button type="link" href={apiRoot+'/knowledge-sources/'+r.id+'/source'}>下载原文件</Button>}
    {manage&&r.tenant_id&&<Button onClick={()=>void action.execute(async()=>{await api('/rule-sets/'+r.id,'PATCH',{active:!r.active});await refresh();})}>{r.active?'停用':'启用'}</Button>}
  </Space>}><div className="rule-content">{r.content}</div></Card>):<Empty description="暂无规则资料"/>}</div></>;
}

function Audit(){
  const [items,setItems]=useState<Event[]>([]);
  const action=useAction();
  useEffect(()=>{void action.execute(async()=>setItems(await api<Event[]>('/audit-events')));},[]);
  return <><div className="page-head"><h1>操作审计</h1></div><Card className="table-wrap"><Table rowKey="id" dataSource={items} columns={[
    {title:'时间',render:(_,e)=>fmt(e.created_at)},{title:'动作',dataIndex:'action_label',ellipsis:true},{title:'操作者',dataIndex:'actor_label',ellipsis:true},{title:'对象',dataIndex:'target_label',ellipsis:true}
  ]}/></Card></>;
}

function ParserLedger(){
  const [items,setItems]=useState<Ledger[]>([]);
  const [entry,setEntry]=useState<Ledger>();
  const [totals,setTotals]=useState<{pages:number;reserved:number}>();
  const action=useAction();
  const refresh=async()=>{
    const [ledger,usage]=await Promise.all([api<Ledger[]>('/admin/parser-ledger'),api<{pages:number;reserved:number}>('/admin/usage')]);
    setItems(ledger);
    setTotals(usage);
  };
  useEffect(()=>{void action.execute(refresh);},[]);
  return <><div className="page-head"><h1>文档解析台账</h1></div>
  {totals&&<div className="metrics"><Card className="metric"><span>本月确认 / 平台上限</span><strong>{totals.pages} / 2400</strong></Card>
    <Card className="metric"><span>本月预占页数</span><strong>{totals.reserved}</strong></Card>
    <Card className="metric"><span>每月全平台解析页上限</span><strong>2400</strong></Card></div>}
  {totals&&(totals.pages+totals.reserved>=1920)&&<Alert type="warning" showIcon message="平台本月解析用量已达到 80% 提醒阈值"/>}
  <Card className="table-wrap">
  <Table rowKey="id" dataSource={items} columns={[
    {title:'月份',dataIndex:'period'},{title:'律所',dataIndex:'name'},
    {title:'MinerU 任务号',render:(_,item)=>item.task_id||'本地任务'},
    {title:'预占页数',dataIndex:'reserved'},{title:'确认页数',dataIndex:'units'},
    {title:'解析方式',render:()=> '本地 MinerU'},
    {title:'操作',render:(_,item)=><Button onClick={()=>setEntry(item)}>调整页数</Button>}
  ]}/></Card>
  {entry&&<Modal open title="调整解析页数" onCancel={()=>setEntry(undefined)} footer={null}>
    <Form layout="vertical" initialValues={{pages:entry.units,actual:entry.actual}}
      onFinish={v=>action.execute(async()=>{await api('/admin/parser-ledger/'+entry.id,'PATCH',{pages:v.pages,actual:0});setEntry(undefined);await refresh();})}>
      <Form.Item name="pages" label="修正后的解析页数" rules={[{required:true}]}><InputNumber min={0} precision={0}/></Form.Item>
      <Button type="primary" htmlType="submit" loading={action.loading}>保存调整</Button>
    </Form>
  </Modal>}</>;
}

function Dashboard({user,onLogout}:{user:User;onLogout:()=>void}){
  const admin=user.role==='PLATFORM_ADMIN';
  const [tab,setTab]=useState(admin?'firms':'reviews');
  const [id,setId]=useState<string>();
  const [create,setCreate]=useState(false);
  const [batchCreate,setBatchCreate]=useState(false);
  const [batchReload,setBatchReload]=useState(0);
  const [prior,setPrior]=useState<Review>();
  const [items,setItems]=useState<Review[]>([]);
  const [usage,setUsage]=useState<(Usage&{review_limit:number;page_limit:number})>();
  const [filter,setFilter]=useState<string>();
  const [createdBy,setCreatedBy]=useState<string>();
  const [createdFrom,setCreatedFrom]=useState('');
  const [createdTo,setCreatedTo]=useState('');
  const [members,setMembers]=useState<Member[]>([]);
  const action=useAction();
  useEffect(()=>{if(tab==='reviews'&&!id){void action.execute(async()=>{
    const params=new URLSearchParams();if(filter)params.set('state',filter);if(createdBy)params.set('created_by',createdBy);
    if(createdFrom)params.set('created_from',createdFrom);if(createdTo)params.set('created_to',createdTo);
    setItems(await api<Review[]>('/reviews'+(params.size?'?'+params.toString():'')));
    if(user.tenant_admin){setUsage(await api('/quota'));setMembers(await api<Member[]>('/members'));}
  });}},[tab,id,filter,createdBy,createdFrom,createdTo]);
  const menu=admin?[['firms','试点律所',<TeamOutlined/>],['plans','套餐管理',<BookOutlined/>],['ledger','解析台账',<FileSearchOutlined/>],['closures','注销申请',<DatabaseOutlined/>],['audit','操作审计',<AuditOutlined/>]]:
    [['reviews','合同审查',<FileSearchOutlined/>],['rules','知识与规则',<BookOutlined/>],...(user.tenant_admin?[['team','律所成员',<TeamOutlined/>],['tenant-data','数据导出',<DatabaseOutlined/>],['audit','操作审计',<AuditOutlined/>]]:[])];
  return <div className="shell"><aside className="sidebar"><Brand/><nav className="nav">{menu.map(([key,label,icon])=><button key={String(key)} className={tab===key?'active':''} onClick={()=>{setTab(String(key));setId(undefined);}}>{icon}{label}</button>)}</nav></aside>
  <main className="main"><div className="topbar"><span className="muted small-text">{admin?'平台管理后台':'律所工作台'}</span><Space wrap><span>{user.email}</span><Button icon={<LogoutOutlined/>} type="text" onClick={()=>void action.execute(async()=>{await api('/auth/logout','POST');onLogout();})}>退出</Button></Space></div>
    {tab==='firms'&&<Firms/>}{tab==='plans'&&<Plans/>}{tab==='ledger'&&<ParserLedger/>}{tab==='team'&&<Team user={user}/>}
    {tab==='rules'&&<Rules manage={user.tenant_admin}/>}
    {tab==='tenant-data'&&<TenantData/>}
    {tab==='closures'&&<ClosureRequests/>}
    {tab==='audit'&&<Audit/>}
    {tab==='reviews'&&(id?<Workspace id={id} user={user} onBack={()=>setId(undefined)} onNew={p=>{setPrior(p);setCreate(true);}}/>:<>
      <div className="page-head"><div><p className="eyebrow">律所工作台</p><h1>合同审查</h1><span className="muted">管理您的合同、风险建议和律师复核。</span></div>
      <Space wrap><Button onClick={()=>setBatchCreate(true)}>批量上传</Button><Button type="primary" icon={<PlusOutlined/>} onClick={()=>{setPrior(undefined);setCreate(true);}}>新建审查</Button></Space></div>
      {usage&&<><div className="metrics"><Card className="metric"><span>已完成审查 / 月额度</span><strong>{usage.reviews} / {usage.review_limit}</strong></Card><Card className="metric"><span>处理中审查预占</span><strong>{usage.review_reserved}</strong></Card><Card className="metric"><span>已结算解析页 / 月额度</span><strong>{usage.pages} / {usage.page_limit}</strong></Card><Card className="metric"><span>解析页预占</span><strong>{usage.page_reserved}</strong></Card></div>
      {(usage.review_warning||usage.page_warning)&&<Alert type="warning" showIcon message="本月已用量加处理中预占达到提醒阈值"/>}</>}
      <BatchList refreshKey={batchReload} onOpen={reviewId=>setId(reviewId)}/>
      <Card className="table-wrap" title="合同工作区" extra={<Space wrap>
        <Select allowClear placeholder="全部状态" value={filter} onChange={setFilter} style={{width:140}} options={Object.entries(labels).map(([value,label])=>({value,label}))}/>
        {user.tenant_admin&&<Select allowClear placeholder="全部创建人" value={createdBy} onChange={setCreatedBy} style={{width:190}} options={members.filter(m=>m.active).map(m=>({value:m.email,label:m.email}))}/>}
        <Space size={4}><span className="muted">开始</span><Input type="date" aria-label="开始日期" value={createdFrom} onChange={e=>setCreatedFrom(e.target.value)} style={{width:150}}/></Space>
        <Space size={4}><span className="muted">结束</span><Input type="date" aria-label="结束日期" value={createdTo} onChange={e=>setCreatedTo(e.target.value)} style={{width:150}}/></Space>
      </Space>}>
        <Table rowKey="id" dataSource={items} columns={[{title:'合同名称',render:(_,t)=><Button type="link" onClick={()=>setId(t.id)}>{t.title}</Button>},{title:'合同类型',render:(_,t)=>categories[t.category]},{title:'状态',render:(_,t)=><Status state={t.state}/>},{title:'创建时间',render:(_,t)=>fmt(t.created_at)}]}/>
      </Card></>)}
    {create&&<NewReview prior={prior} close={()=>setCreate(false)} created={value=>{setCreate(false);setId(value);}}/>}
    {batchCreate&&<BatchUpload close={()=>setBatchCreate(false)} created={()=>setBatchReload(value=>value+1)}/>}
  </main></div>;
}

function Root(){
  const [user,setUser]=useState<User|null>();
  useEffect(()=>{if(location.hash.startsWith('#invite/')||location.hash.startsWith('#reset/')){setUser(null);return;}api<User>('/auth/me').then(setUser).catch(()=>setUser(null));},[]);
  if(user===undefined)return <div className="main">正在加载…</div>;
  if(!user)return <Login onLogin={setUser}/>;
  if(user.must_change_password)return <ChangeInitialPassword user={user} onLogout={()=>setUser(null)}/>;
  return <Dashboard user={user} onLogout={()=>setUser(null)}/>;
}

createRoot(document.getElementById('root')!).render(<ConfigProvider locale={zhCN} theme={{token:{colorPrimary:'#235a43',borderRadius:9,colorText:'#1e2a25'}}}><AntApp><Root/></AntApp></ConfigProvider>);

