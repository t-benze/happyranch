/** THR-336 scenarios in the existing ordinary-build CDP venue. These are
 * controlled HTTP stimuli; native classification is checked by the S7a keeper. */
const clone = structuredClone;
const quote = JSON.stringify;
export function createTaskRunGroupingFixture(seed, org) {
  const source = 'TASK-501', ordinary = 'TASK-502';
  const coding = seed.definitions.definitions.find(d => d.pin.identity === 'release/happyranch/coding' && d.pin.version === 3);
  const definition = JSON.parse(coding.definition_json);
  const legacyDefinition = seed.definitions.definitions.find(d => d.pin.compiler === 'workflow-sequential-compiler@1');
  // Small declared graph for readable browser scenarios, using the exported ABI.
  const nodes = ['develop', 'review', 'qa', 'finalize'];
  const roles = ['developer', 'reviewer', 'qa', 'final_manager'];
  const declared = { ...definition, nodes: nodes.map((id, i) => ({ ...definition.nodes[0], id, role: roles[i] })) };
  let state = 'held', mode = 'ok', details = [], tasks = new Map(), held = [];
  const task = (id, parent, agent, status = 'completed', brief = 'Synthetic task') => ({ task_id: id, parent_task_id: parent, assigned_agent: agent,
    status, brief, team: 'engineering', block_kind: null, created_at: '2026-12-11T08:00:00+00:00', updated_at: '2026-12-11T08:01:00+00:00', closed_at: null,
    cancelled_at: null, revisit_of_task_id: null, session_timeout_seconds: null });
  const fixture = {
    active: false, source, ordinary,
    get details() { return details; },
    set(next = 'held', read = 'ok') {
      fixture.active = true; state = next; mode = read; held = [];
      tasks = new Map([[source, task(source, null, 's3_manager', state === 'initiator-finished' ? 'completed' : 'in_progress', 'Prepare the settings update')],
        [ordinary, task(ordinary, source, 's3_author', 'in_progress', 'Ordinary child still working')]]);
      details = [42,43,40,3].map((number, runIndex) => {
        const carrier = `TASK-CARRIER-${number}`, runId = `synthetic-run-${number}`;
        tasks.set(carrier, task(carrier, source, null, 'pending', 'Internal workflow placeholder'));
        const visits = (number === 42 ? state === 'loopback' ? [0,1,0,1,0] : ['completed','initiator-finished'].includes(state) ? [0,1,0,1,2,2,3] : [0,1,0,1,2,2] : number === 3 ? [0] : [0,1,2,3]).map((index, ordinal) => {
          const id = `visit-${number}-${ordinal+1}`;
          const taskId = number === 3 ? 'TASK-SEQ-seq-visit-' + '8f'.repeat(32) : `TASK-${number*100+ordinal+1}`;
          const failed = number === 42 && index === 2;
          const agent = ['s3_author','s3_reviewer','s3_qa','s3_manager'][index];
          const status = failed ? 'failed' : 'completed';
          tasks.set(taskId, task(taskId, carrier, agent, status, `${roles[index]} synthetic visit`));
          return { id, node_id: nodes[index], ordinal: ordinal+1, state: failed ? 'held' : 'completed', selected: true,
            assignment_id: `assignment-${number}-${index}`, assignment_generation: 1, accepted_result_id: null,
            outcome: index === 1 ? ordinal === 1 ? 'REQUEST_CHANGES' : 'APPROVE' : failed ? null : 'produced', findings: [], content_provenance: 'agent_reported',
            native: { kind: 'engine_authenticated', task_id: taskId, principal: agent, session_id: null, result_id: null, terminal_digest: null, outer_digest: null } };
        });
        let runState = number === 42 ? 'held' : number === 43 ? 'running' : 'finished';
        let progress = number === 43 ? 'executing' : null;
        if (number === 43 && state === 'two-held') { runState='held';progress=null; }
        let outcome = number === 3 ? 'cancelled' : number === 40 ? 'completed' : null;
        if (number === 42 && ['queued','executing','finishing','cancelling'].includes(state)) { runState = 'running'; progress = {finishing:'result_pending_settlement'}[state] ?? state; }
        if (number === 42 && ['completed','failed','cancelled','initiator-finished'].includes(state)) { runState = 'finished'; outcome = state === 'initiator-finished' ? 'completed' : state; }
        if (number === 42 && state === 'loopback') { runState = 'running'; progress = 'executing'; }
        if (number === 42 && ['running'].includes(runState)) {
          const v=visits.at(-1); v.state=progress==='queued'?'queued':progress==='result_pending_settlement'?'waiting':'running';
          const native=tasks.get(v.native.task_id); native.status=progress==='queued'?'pending':'in_progress';
        }
        if (number === 42 && outcome === 'failed') visits.at(-1).findings=['Synthetic QA failure cause'];
        const current = number === 42 ? visits.at(-1) : number === 43 ? visits.at(-1) : null;
        const run = { abi:'@2', history_label:'current_v2', id:runId, run_number:number, display_id:`RUN-${number}`,
          definition_id:coding.id, definition:clone(coding.pin), settings_id:'synthetic-settings', settings:{generation:1,snapshot_digest:'a'.repeat(64)},
          initiator_task_id:source, initiator_agent_id:'s3_manager', state:runState, terminal_outcome:outcome, progress,
          active_visit_id:runState === 'running' ? current?.id ?? null : null,
          hold:runState === 'held' ? {event_id:'held-synthetic',node_id:current.node_id,visit_id:current.id,cause:'task_timed_out_without_result'} : null,
          visits:visits.length,result_events:visits.length,stored_events:visits.length,recoveries:1,
          tasks:[{task_id:source,relationship:'source',visit_id:null},{task_id:carrier,relationship:'carrier',visit_id:null},...visits.map(v=>({task_id:v.native.task_id,relationship:'visit',visit_id:v.id}))] };
        return {format:'workflow-sequential-run-view@2',org_slug:org,run,definition_json:JSON.stringify(declared),request:'Synthetic grouping request',inputs:[],
          assignments:nodes.map((node_id,i)=>({id:`assignment-${number}-${i}`,node_id,role:roles[i],generation:1,principal:['s3_author','s3_reviewer','s3_qa','s3_manager'][i],principal_source:'run',predecessor_id:null,snapshot_digest:'b'.repeat(64),requested:{model:null,reasoning_effort:null},origins:{model:'agent_default',reasoning_effort:'agent_default'},selection:{model_override:null,reasoning_effort_override:null,override_source:null},effective:{model:null,reasoning_effort:null},executor:{name:'synthetic',kind:'synthetic',workspace_adapter_id:null,command_adapter_id:null}})),
          controls:[],native_cancellations:[],visits,outputs:[]};
      });
      const old = details.find(d => d.run.run_number === 3);
      const limits = JSON.parse(legacyDefinition.definition_json).limits;
      const legacyRun = {id:old.run.id,run_number:3,display_id:'RUN-3',definition_id:legacyDefinition.id,definition:clone(legacyDefinition.pin),settings_id:'legacy-settings',settings:{generation:1,snapshot_digest:'c'.repeat(64)},state:'cancelled',active_visit_id:null,counters:{epoch:1,content_returns:0,visits:1,events:1},tasks:old.run.tasks};
      const visits=old.visits.map(v=>({id:v.id,node_id:v.node_id,ordinal:v.ordinal,epoch:1,task_id:v.native.task_id,principal:v.native.principal,state:'cancelled',selected:true,outcome:null,findings:[]}));
      visits.forEach(v=>{tasks.get(v.task_id).status='cancelled';});
      Object.assign(old,{format:'workflow-sequential-history-view@2',run:legacyRun,abi:'@1',history_label:'historical_v1',detail:{format:'workflow-sequential-run-view@1',run:legacyRun,request:'Legacy synthetic run',bindings:roles.map((role,i)=>({role,principal:['s3_author','s3_reviewer','s3_qa','s3_manager'][i]})),inputs:[],holds:[],limits,effective_limits:limits,reducer_counters:legacyRun.counters,visits,outputs:[]}});
      if (state === 'paused') tasks.get(source).pause = {org_slug:org,root_task_id:source,lifecycle_status:'in_progress',held:true,effective_hold:true,generation:1,control_state:'paused',paused_at:'2026-12-11T08:00:00+00:00',resumed_at:null,blockers:[],evidence_complete:true,observed_at:'2026-12-11T08:01:00+00:00'};
    },
    setLegacyHold(cause, action) {
      fixture.set('held');
      const old = details.find(d => d.run.run_number === 3);
      old.run.state = 'held';
      const visit = old.detail.visits[0];
      visit.state = 'held';
      tasks.get(visit.task_id).status = 'completed';
      old.detail.holds = [{ visit_id: visit.id, cause, next_owner: 'accountable_manager', action }];
    },
    setRead(value) { mode = value; }, release() { mode='ok'; held.splice(0).forEach(f=>f()); },
    handle(req,res,leaf) {
      const json=(status,body)=>{res.writeHead(status,{'content-type':'application/json','cache-control':'no-store'});res.end(JSON.stringify(body));};
      const send = value => {
        if (mode==='loading') held.push(()=>json(200,value));
        else if (mode==='denied') json(403,{detail:{code:'synthetic_denied'}});
        else if (mode==='unavailable') json(409,{detail:{format:'workflow-sequential-unavailable@2',org_slug:org,state:'unavailable',code:'history_unverified'}});
        else json(200,value);
      };
      if (leaf === 'workflows/sequential/views/v2/runs') {send({format:'workflow-sequential-runs-view@2',org_slug:org,storage:'readable',runs:details.map(d=>d.format==='workflow-sequential-history-view@2'?{abi:'@1',history_label:'historical_v1',run:d.run}:d.run),next_cursor:null});return true;}
      const run=details.find(d=>leaf===`workflows/sequential/views/v2/runs/${d.run.id}`);
      if(run){send(run.format==='workflow-sequential-history-view@2'?{format:run.format,org_slug:org,abi:'@1',history_label:'historical_v1',detail:run.detail}:run);return true;}
      if (leaf===`workflows/sequential/definitions/${legacyDefinition.id}`) {json(200,legacyDefinition);return true;}
      const match=leaf.match(/^tasks\/([^/]+)(.*)$/);
      if(!match)return false;
      const id=decodeURIComponent(match[1]),suffix=match[2];
      const record=tasks.get(id); if(!record)return false;
      if(suffix==='/sequential-workflows'){send({format:'workflow-sequential-task-runs@2',org_slug:org,task_id:id,storage:'readable',runs:details.filter(d=>d.run.tasks.some(t=>t.task_id===id)).map(d=>d.format==='workflow-sequential-history-view@2'?{abi:'@1',history_label:'historical_v1',run:d.run}:d.run),next_cursor:null});return true;}
      function tree(taskId){const r=tasks.get(taskId);return {task_id:taskId,status:r.status,brief:r.brief,assigned_agent:r.assigned_agent,output_summary:null,children:[...tasks.values()].filter(t=>t.parent_task_id===taskId).map(t=>tree(t.task_id))};}
      if(suffix==='/recall'){json(200,tree(id));return true;}
      if(suffix==='/events'){res.writeHead(200,{'content-type':'text/event-stream','cache-control':'no-store'});res.write('data: '+JSON.stringify({type:'audit',action:'workflow_started',timestamp:'2026-12-11T08:00:00+00:00',agent:'s3_manager',payload:{source_task_id:source,carrier_task_id:'TASK-CARRIER-42',children:[{task_id:'TASK-CARRIER-42'},{task_id:'TASK-4206'}]}})+'\n\n');return true;}
      if(suffix===''){
        const root=tree(id),all=[];const pending=[root];while(pending.length){const n=pending.pop();all.push(n.task_id);pending.push(...n.children);}
        const isStep=record.parent_task_id?.startsWith('TASK-CARRIER-')??false;
        json(200,{task:record,pause:record.pause,workflow_presentation:{task_ids:all,carrier_task_ids:[...all.filter(t=>t.startsWith('TASK-CARRIER-')),...(isStep?[record.parent_task_id]:[])],step_task_ids:all.filter(t=>tasks.get(t).parent_task_id?.startsWith('TASK-CARRIER-')),parent_task_id:isStep?source:record.parent_task_id,is_step:isStep,is_carrier:id.startsWith('TASK-CARRIER-')},results:[],audit_log:[],revisit_chain:[],direct_revisits:[],predecessor_prior_status:null,active_chain:null,superseded_by_task_id:null,work_status:null,escalation_reason:null});return true;
      }
      return false;
    },
  };
  return fixture;
}

export async function runTaskRunGroupingCases(h,{org,fixture:f,selected}) {
  const {openPage,closePage,evaluate,waitTrue,clickSrc,capture,check,beginCase,endCase,base,tr,seedLocale,ledger,cdp,crossTabSwitch}=h;
  const [,locale='en',widthText='390',theme='light']=selected.split('-');
  const actualLocale=selected.includes('zh-CN')?'zh-CN':locale;
  const width=selected.includes('1440')?1440:Number(widthText)||390;
  const actualTheme=selected.endsWith('dark')?'dark':'light';
  const g=f.grouping;
  const contains=text=>`document.querySelector('main').textContent.includes(${quote(text)})`;
  const noCarrier=`!document.querySelector('main').textContent.includes('TASK-CARRIER-') && ![...document.querySelectorAll('main a')].some(a=>a.href.includes('TASK-CARRIER-'))`;
  const overflow=`document.documentElement.scrollWidth <= innerWidth+1`;
  const open=async(route)=>openPage(`${base}/orgs/${org}/${route}`,{width,height:width===390?844:900,init:`${seedLocale(actualLocale)}\nlocalStorage.setItem('happyranch.theme',${quote(actualTheme)});`});
  const shot=async(page,name)=>capture(page,`grouping-${name}-${actualLocale}-${width}-${actualTheme}`,{locale:actualLocale,width,theme:actualTheme,scope:'synthetic HTTP / shipping ordinary bundle'});
  if (selected.startsWith('W10')) {
    const labels={queued:'taskRuns.queued',executing:'taskRuns.executing',finishing:'taskRuns.finishing',cancelling:'taskRuns.cancelling',cancelled:'taskRuns.cancelled',completed:'taskRuns.completed',failed:'taskRuns.failed',loopback:'taskRuns.executing','initiator-finished':'taskRuns.completed',paused:'taskRuns.paused','two-held':'taskRuns.heldMany'};
    for(const [state,key] of Object.entries(labels)) {
      beginCase(selected+'-'+state,'Recorded run state stays independent of native task state');
      g.set(state);const page=await open(`tasks/${g.source}`);
      await waitTrue(page,contains('RUN-42'),'state group');
      const group="[...document.querySelectorAll('main section[aria-labelledby]')].find(s=>s.querySelector('h3 button')?.textContent.includes('RUN-42'))";
      check(state+' displayed',await evaluate(page,['paused','two-held'].includes(state)?contains(tr(actualLocale,key,{count:2})):`${group}.textContent.includes(${quote(tr(actualLocale,key))})`),true);
      check(state+' carrier absent',await evaluate(page,noCarrier),true);
      check(state+' responsive',await evaluate(page,overflow),true);
      if(['queued','executing','finishing','cancelling'].includes(state))check('declared position does not count retry visits',await evaluate(page,`${group}.textContent.includes(${quote(tr(actualLocale,'taskRuns.step',{position:3,total:4}))})`),true);
      if(state==='loopback')check('loop-back lowers declared position',await evaluate(page,`${group}.textContent.includes(${quote(tr(actualLocale,'taskRuns.step',{position:1,total:4}))})`),true);
      if(state==='failed')check('recorded failure cause',await evaluate(page,`${group}.textContent.includes('Synthetic QA failure cause')`),true);
      if(['completed','initiator-finished'].includes(state))check('completed final allows full progress',await evaluate(page,`${group}.textContent.includes(${quote(tr(actualLocale,'taskRuns.step',{position:4,total:4}))})`),true);
      await evaluate(page,`${group}.scrollIntoView({block:'center'})`);await shot(page,'state-'+state);
      await closePage(page);endCase();
    }
    return;
  }
  beginCase(selected,'THR336 carrier-free grouping, attempts, breadcrumb, fallback, focus and responsive layout');
  const from=ledger.length;
  g.set('held');
  let page=await open(`tasks/${g.source}`);
  await waitTrue(page,contains('RUN-42'),'held groups mounted');
  await waitTrue(page,contains(tr(actualLocale,'taskRuns.notStarted')),'unreached step');
  check('no carrier in initiator sections/links',await evaluate(page,noCarrier),true);
  check('newest run first and all groups',await evaluate(page,`[...document.querySelectorAll('main h3 button[aria-expanded]')].map(b=>b.textContent.match(/RUN-\\d+/)?.[0])`),['RUN-43','RUN-42','RUN-40','RUN-3']);
  check('every QA attempt retained',await evaluate(page,`[...document.querySelectorAll('main li')].filter(n=>n.textContent.includes('TASK-4205')||n.textContent.includes('TASK-4206')).length`),2);
  check('held badge and explanatory recovery',await evaluate(page,`${contains(tr(actualLocale,'taskRuns.heldOne'))} && ${contains(tr(actualLocale,'taskRuns.recovery'))}`),true);
  check('no hold-time placeholder',await evaluate(page,`!document.querySelector('main').textContent.includes('Held since')`),true);
  check('no horizontal page overflow',await evaluate(page,overflow),true);
  const toggle=`[...document.querySelectorAll('main h3 button')].find(b=>b.textContent.includes('RUN-42'))`;
  await cdp.send('Page.bringToFront',{},page.sessionId);
  await evaluate(page,`${toggle}.scrollIntoView({block:'center'}); ${toggle}.focus()`);
  await cdp.send('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,nativeVirtualKeyCode:13,text:'\r'},page.sessionId);
  await cdp.send('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,nativeVirtualKeyCode:13},page.sessionId);
  check('keyboard collapse/focus',await waitTrue(page,`${toggle}.getAttribute('aria-expanded')==='false' && document.activeElement===${toggle}`,'keyboard collapse'),true);
  await evaluate(page,`window.__groupCollapse=${toggle}; window.__groupFocus=document.activeElement; true`);
  for (const nextLocale of [actualLocale==='en'?'zh-CN':'en', actualLocale]) {
    const localeStart=ledger.length;
    const {localeEnd}=await crossTabSwitch(page,nextLocale,{background:true});
    check(nextLocale+' locale preserves collapse node/state/focus',await evaluate(page,`window.__groupCollapse===${toggle} && ${toggle}.getAttribute('aria-expanded')==='false' && document.activeElement===window.__groupFocus`),true);
    check(nextLocale+' locale causes no API requests',ledger.slice(localeStart,localeEnd).filter(r=>r.path.startsWith('/api/')),[]);
  }
  await clickSrc(page,toggle);
  await waitTrue(page,`${toggle}.getAttribute('aria-expanded')==='true'`,'pointer expansion');
  check('terminal groups collapsed at 3+ runs',await evaluate(page,`[...document.querySelectorAll('main h3 button')].filter(b=>b.textContent.includes('RUN-40')||b.textContent.includes('RUN-3')).every(b=>b.getAttribute('aria-expanded')==='false')`),true);
  const eventToggle="[...document.querySelectorAll('main button')].find(b=>b.textContent.includes('workflow_started'))";
  check('structured native event received',await waitTrue(page,`Boolean(${eventToggle})`,'native event'),true);
  await clickSrc(page,eventToggle);
  check('expanded event hides carrier references',await evaluate(page,noCarrier),true);
  await evaluate(page,`${toggle}.scrollIntoView({block:'start'})`);
  await shot(page,'initiator-held');
  const legacyToggle="[...document.querySelectorAll('main h3 button')].find(b=>b.textContent.includes('RUN-3'))";
  await clickSrc(page,legacyToggle);
  check('legacy full ID available on hover/copy',await waitTrue(page,"Boolean(document.querySelector('main a[title^=\"TASK-SEQ-seq-visit-\"]'))",'legacy full ID'),true);
  check('legacy expanded group no page overflow',await evaluate(page,overflow),true);
  await closePage(page);
  page=await open('tasks/TASK-4206');
  await waitTrue(page,contains('RUN-42'),'step breadcrumb');
  check('step links to initiator, run and QA attempt 2',await evaluate(page,`Boolean(document.querySelector('main nav[aria-label] a[href$="/tasks/TASK-501"]')) && ${contains(tr(actualLocale,'taskRuns.attempt',{count:2}))}`),true);
  check('native failure stays separate from held run',await evaluate(page,`${contains(tr(actualLocale,'taskRuns.failed'))} && ${contains(tr(actualLocale,'taskRuns.held'))}`),true);
  check('no carrier on step detail',await evaluate(page,noCarrier),true);
  check('step page no overflow',await evaluate(page,overflow),true);
  await shot(page,'step-held');await closePage(page);
  for(const route of ['workflows/runs','workflows/runs/synthetic-run-42']){
    page=await open(route);await waitTrue(page,contains('RUN-42'),'run surface');
    check('no carrier on '+route,await evaluate(page,noCarrier),true);
    check('run page no overflow',await evaluate(page,overflow),true);
    await shot(page,route.endsWith('42')?'run-detail':'run-list');await closePage(page);
  }
  page=await open('tasks/'+encodeURIComponent('TASK-SEQ-seq-visit-'+'8f'.repeat(32)));
  await waitTrue(page,contains('RUN-3'),'legacy step breadcrumb');
  check('legacy step no carrier/overflow',await evaluate(page,`${noCarrier} && ${overflow}`),true);
  await shot(page,'step-legacy');await closePage(page);
  for(const mode of ['loading','denied','unavailable']){
    g.set('held',mode);page=await open(`tasks/${g.source}`);
    const expected=mode==='loading'?'taskRuns.loading':'taskRuns.unavailable';
    await waitTrue(page,contains(tr(actualLocale,expected)),mode+' state');
    check(mode+' has no run metadata or carrier',await evaluate(page,`${noCarrier} && !(${contains('RUN-42')})`),true);
    if(mode!=='loading')check(mode+' plain native step fallback',await evaluate(page,contains('TASK-4206')),true);
    await shot(page,'initiator-'+mode);
    if(mode==='loading')g.release();
    await closePage(page);
  }
  for (const [cause, causeKey, action, actionKey] of [
    ['sequential_output_access_unavailable', 'seqwf.cause.outputAccess', 'no_automatic_retry', 'seqwf.action.noRetry'],
    ['sequential_capability_unavailable', 'seqwf.cause.capability', 'no_automatic_retry', 'seqwf.action.noRetry'],
    ['sequential_repository_subject_changed', 'seqwf.cause.subjectChanged', 'new_authorized_run_required_no_automatic_retry', 'seqwf.action.newRun'],
  ]) {
    g.setLegacyHold(cause, action);
    page = await open(`tasks/${g.source}`);
    await waitTrue(page,contains('RUN-3'),'historical held group');
    const group = "[...document.querySelectorAll('main section[aria-labelledby]')].find(s=>s.querySelector('h3 button')?.textContent.includes('RUN-3'))";
    check(cause+' localized on initiator', await evaluate(page,`${group}.textContent.includes(${quote(tr(actualLocale,causeKey))}) && !${group}.textContent.includes(${quote(cause)})`),true);
    check(cause+' recorded owner/action and unavailable resume', await evaluate(page, ['seqwf.owner.accountableManager',actionKey,'taskRuns.historicalRecovery'].map(key=>`${group}.textContent.includes(${quote(tr(actualLocale,key))})`).join(' && ')),true);
    check(cause+' no generic recovery promise or controls',await evaluate(page,`!${group}.textContent.includes(${quote(tr(actualLocale,'taskRuns.recovery'))}) && ${group}.querySelectorAll('button').length===1`),true);
    check(cause+' carrier absent and responsive',await evaluate(page,`${noCarrier} && ${overflow}`),true);
    await evaluate(page,`${group}.scrollIntoView({block:'center'})`);
    await shot(page,'legacy-held-'+cause);
    await closePage(page);
    page=await open('workflows/runs/synthetic-run-3');
    await waitTrue(page,contains(tr(actualLocale,causeKey)),'historical run cause');
    check(cause+' run detail preserves recorded action',await evaluate(page,contains(tr(actualLocale,actionKey))),true);
    check(cause+' run detail carrier absent and responsive',await evaluate(page,`${noCarrier} && ${overflow}`),true);
    await shot(page,'legacy-run-'+cause);
    await closePage(page);
  }
  check('no workflow mutations',ledger.slice(from).filter(r=>r.method!=='GET'&&r.path.includes('/workflows/')),[]);
  endCase();
}
