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
        const limitState = number === 42 && ['limit','limit-cancelled'].includes(state);
        const sequence = (number === 42 ? limitState ? [0,1,0,1,0,1] : state === 'loopback' ? [0,1,0,1,0] : ['completed','initiator-finished'].includes(state) ? [0,1,0,1,2,2,3] : [0,1,0,1,2,2] : number === 3 ? [0] : [0,1,2,3]);
        const visits = sequence.map((index, ordinal) => {
          const id = `visit-${number}-${ordinal+1}`;
          const taskId = number === 3 ? 'TASK-SEQ-seq-visit-' + '8f'.repeat(32) : `TASK-${number*100+ordinal+1}`;
          const failed = number === 42 && index === 2;
          const agent = ['s3_author','s3_reviewer','s3_qa','s3_manager'][index];
          const status = failed ? 'failed' : 'completed';
          tasks.set(taskId, task(taskId, carrier, agent, status, `${roles[index]} synthetic visit`));
          return { id, node_id: nodes[index], ordinal: ordinal+1, state: failed ? 'held' : 'completed', selected: true,
            assignment_id: `assignment-${number}-${index}`, assignment_generation: 1, accepted_result_id: null,
            // Review requests changes only when the next recorded visit returns to Develop (or the return is refused).
            outcome: index === 1 ? sequence[ordinal+1] === 0 || limitState ? 'REQUEST_CHANGES' : 'APPROVE' : failed ? null : 'produced', findings: [], content_provenance: 'agent_reported',
            native: { kind: 'engine_authenticated', task_id: taskId, principal: agent, session_id: null, result_id: null, terminal_digest: null, outer_digest: null } };
        });
        let runState = number === 42 ? 'held' : number === 43 ? 'running' : 'finished';
        let progress = number === 43 ? 'executing' : null;
        if (number === 43 && state === 'two-held') { runState='held';progress=null; }
        let outcome = number === 3 ? 'cancelled' : number === 40 ? 'completed' : null;
        if (number === 42 && ['queued','executing','finishing','cancelling'].includes(state)) { runState = 'running'; progress = {finishing:'result_pending_settlement'}[state] ?? state; }
        if (number === 42 && ['completed','failed','cancelled','initiator-finished'].includes(state)) { runState = 'finished'; outcome = state === 'initiator-finished' ? 'completed' : state; }
        if (number === 42 && state === 'limit-cancelled') { runState = 'finished'; outcome = 'cancelled'; }
        if (number === 42 && state === 'loopback') { runState = 'running'; progress = 'executing'; }
        if (number === 42 && ['running'].includes(runState)) {
          const v=visits.at(-1); v.state=progress==='queued'?'queued':progress==='result_pending_settlement'?'waiting':'running';
          const native=tasks.get(v.native.task_id); native.status=progress==='queued'?'pending':'in_progress';
        }
        if (number === 42 && outcome === 'failed') visits.at(-1).findings=['Synthetic QA failure cause'];
        // RUN-43's last (Final) visit is the active or held one: no recorded outcome yet; running while executing.
        if (number === 43) {
          const v=visits.at(-1); v.outcome=null; v.state=runState==='running'?'running':'held';
          if(runState==='running') tasks.get(v.native.task_id).status='in_progress';
        }
        // THR-424 P1 server facts in the merged run-view@2 shape (sequential_views.py): destination follows the
        // recorded outcome; revision = admitted returns into the visit's node before it; a QA retry (null
        // outcome) has no destination and spends no return. The refused sixth Review (return limit 2 of 2)
        // keeps its requested destination with a null outcome and no accepted result.
        const ended = outcome === 'completed' ? 'terminal' : null;
        const returns = {};
        visits.forEach((v, i) => {
          v.revision = returns[v.node_id] ?? 0;
          const next = visits[i + 1];
          if (v.outcome === null) v.destination = null;
          else if (next) {
            const back = nodes.indexOf(next.node_id) <= nodes.indexOf(v.node_id);
            v.destination = { kind: 'node', node_id: next.node_id, is_return: back };
            if (back) returns[next.node_id] = (returns[next.node_id] ?? 0) + 1;
          } else v.destination = ended ? { kind: ended } : null;
        });
        if (limitState) {
          const v = visits.at(-1);
          v.outcome = null; v.state = 'held'; v.destination = { kind: 'node', node_id: 'develop', is_return: true };
          v.findings = [];
        }
        const current = number === 42 ? visits.at(-1) : number === 43 ? visits.at(-1) : null;
        const run = { abi:'@2', history_label:'current_v2', id:runId, run_number:number, display_id:`RUN-${number}`,
          definition_id:coding.id, definition:clone(coding.pin), settings_id:'synthetic-settings', settings:{generation:1,snapshot_digest:'a'.repeat(64)},
          initiator_task_id:source, initiator_agent_id:'s3_manager', state:runState, terminal_outcome:outcome, progress,
          active_visit_id:runState === 'running' ? current?.id ?? null : null,
          hold:runState === 'held' ? {event_id:'held-synthetic',node_id:current.node_id,visit_id:current.id,cause:limitState ? 'revision_limit_exhausted' : 'task_timed_out_without_result'} : null,
          visits:visits.length,result_events:visits.length,stored_events:visits.length,recoveries:number === 42 && state === 'no-recovery' ? 0 : 1,
          tasks:[{task_id:source,relationship:'source',visit_id:null},{task_id:carrier,relationship:'carrier',visit_id:null},...visits.map(v=>({task_id:v.native.task_id,relationship:'visit',visit_id:v.id}))] };
        const runDefinition = number === 42 && state === 'no-recovery' ? { ...declared, limits: { ...declared.limits, max_recoveries: 0 } } : declared;
        const controls = number === 42 && state === 'limit-cancelled' ? [{ id:'control-42-cancel', event_id:'event-42-cancel', event_sequence:99, operation_key:'synthetic-cancel', action:'cancel',
          actor_task_id:source, actor_principal:'s3_manager', actor_session_id:'synthetic-session', actor_result_id:1, expected_cas:1, expected_held_event_id:'held-synthetic',
          new_visit_id:null, request_digest:'d'.repeat(64), receipt_digest:'e'.repeat(64) }] : [];
        return {format:'workflow-sequential-run-view@2',org_slug:org,run,definition_json:JSON.stringify(runDefinition),request:'Synthetic grouping request',inputs:[],
          return_counters:[{node_id:'develop',used:returns.develop ?? 0,limit:2}],
          assignments:nodes.map((node_id,i)=>({id:`assignment-${number}-${i}`,node_id,role:roles[i],generation:1,principal:['s3_author','s3_reviewer','s3_qa','s3_manager'][i],principal_source:'run',predecessor_id:null,snapshot_digest:'b'.repeat(64),requested:{model:null,reasoning_effort:null},origins:{model:'agent_default',reasoning_effort:'agent_default'},selection:{model_override:null,reasoning_effort_override:null,override_source:null},effective:{model:null,reasoning_effort:null},executor:{name:'synthetic',kind:'synthetic',workspace_adapter_id:null,command_adapter_id:null}})),
          controls,native_cancellations:[],visits,outputs:[]};
      });
      const old = details.find(d => d.run.run_number === 3);
      const limits = JSON.parse(legacyDefinition.definition_json).limits;
      const legacyRun = {id:old.run.id,run_number:3,display_id:'RUN-3',definition_id:legacyDefinition.id,definition:clone(legacyDefinition.pin),settings_id:'legacy-settings',settings:{generation:1,snapshot_digest:'c'.repeat(64)},state:'cancelled',active_visit_id:null,counters:{epoch:1,content_returns:0,visits:1,events:1},tasks:old.run.tasks};
      const visits=old.visits.map(v=>({id:v.id,node_id:v.node_id,ordinal:v.ordinal,epoch:1,task_id:v.native.task_id,principal:v.native.principal,state:'cancelled',selected:true,outcome:null,findings:[]}));
      visits.forEach(v=>{tasks.get(v.task_id).status='cancelled';});
      Object.assign(old,{format:'workflow-sequential-history-view@2',run:legacyRun,abi:'@1',history_label:'historical_v1',detail:{format:'workflow-sequential-run-view@1',run:legacyRun,request:'Legacy synthetic run',bindings:roles.map((role,i)=>({role,principal:['s3_author','s3_reviewer','s3_qa','s3_manager'][i]})),inputs:[],holds:[],limits,effective_limits:limits,reducer_counters:legacyRun.counters,visits,outputs:[]}});
      if (state === 'paused') tasks.get(source).pause = {org_slug:org,root_task_id:source,lifecycle_status:'in_progress',held:true,effective_hold:true,generation:1,control_state:'paused',paused_at:'2026-12-11T08:00:00+00:00',resumed_at:null,blockers:[],evidence_complete:true,observed_at:'2026-12-11T08:01:00+00:00'};
    },
    setShutdown(state, cleanup, status = 'cancelled') {
      fixture.set(state);
      const {run, visits} = details.find(d => d.run.run_number === 42);
      const visit = visits.at(-1);
      tasks.get(visit.native.task_id).status = status;
      if (state !== 'cancelling') Object.assign(visit, {state:'cancelled', selected:false});
      visit.findings = [];
      run.cancellation = {origin:'founder_cancel', step_task_id:visit.native.task_id,
        reason:state === 'failed' ? 'Shutdown unconfirmed' : null, cleanup, timing_uncertain:state === 'failed'};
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
      // `network*` modes drop the connection (a transport failure, kept as refreshFailed by the hooks);
      // `detail-unavailable` serves the lists but refuses each run detail with 409 history_unverified;
      // `detail-mixed` refuses only the terminal RUN-40 and RUN-3 details.
      const drop=()=>{req.socket.destroy();return true;};
      const send = (value, kind = 'list', runNumber = null) => {
        if (mode==='network') drop();
        else if ((mode==='detail-unavailable' || mode==='detail-mixed' && [40,3].includes(runNumber)) && kind==='detail') json(409,{detail:{format:'workflow-sequential-unavailable@2',org_slug:org,state:'unavailable',code:'history_unverified'}});
        else if (mode==='detail-unavailable' || mode==='detail-mixed') json(200,value);
        else if (mode==='loading') held.push(()=>json(200,value));
        else if (mode==='denied') json(403,{detail:{code:'synthetic_denied'}});
        else if (mode==='unavailable') json(409,{detail:{format:'workflow-sequential-unavailable@2',org_slug:org,state:'unavailable',code:'history_unverified'}});
        else json(200,value);
      };
      if (leaf === 'workflows/sequential/views/v2/runs') {send({format:'workflow-sequential-runs-view@2',org_slug:org,storage:'readable',runs:details.map(d=>d.format==='workflow-sequential-history-view@2'?{abi:'@1',history_label:'historical_v1',run:d.run}:d.run),next_cursor:null});return true;}
      const run=details.find(d=>leaf===`workflows/sequential/views/v2/runs/${d.run.id}`);
      if(run){send(run.format==='workflow-sequential-history-view@2'?{format:run.format,org_slug:org,abi:'@1',history_label:'historical_v1',detail:run.detail}:run,'detail',run.run.run_number);return true;}
      if (leaf===`workflows/sequential/definitions/${legacyDefinition.id}`) {json(200,legacyDefinition);return true;}
      const match=leaf.match(/^tasks\/([^/]+)(.*)$/);
      if(!match)return false;
      const id=decodeURIComponent(match[1]),suffix=match[2];
      const record=tasks.get(id); if(!record)return false;
      if(suffix==='/sequential-workflows'){
        const runs=details.filter(d=>d.run.tasks.some(t=>t.task_id===id)).map(d=>d.format==='workflow-sequential-history-view@2'?{abi:'@1',history_label:'historical_v1',run:d.run}:d.run);
        // `network-last`: the first page is served and the later cursor page drops (a failed later page).
        if(mode==='network-last'){
          if(new URL(req.url,'http://private').searchParams.get('cursor'))return drop();
          json(200,{format:'workflow-sequential-task-runs@2',org_slug:org,task_id:id,storage:'readable',runs:runs.slice(0,1),next_cursor:'synthetic-page-2'});return true;
        }
        send({format:'workflow-sequential-task-runs@2',org_slug:org,task_id:id,storage:'readable',runs,next_cursor:null});return true;}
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
  // `zh-CN` contains a hyphen, so read the width as the first 3-4 digit segment.
  const width=Number(selected.match(/-(\d{3,4})(?=-|$)/)?.[1] ?? widthText)||390;
  const actualTheme=selected.endsWith('dark')?'dark':'light';
  const g=f.grouping;
  const contains=text=>`document.querySelector('main').textContent.includes(${quote(text)})`;
  const noCarrier=`!document.querySelector('main').textContent.includes('TASK-CARRIER-') && ![...document.querySelectorAll('main a')].some(a=>a.href.includes('TASK-CARRIER-'))`;
  const overflow=`document.documentElement.scrollWidth <= innerWidth+1`;
  // THR-424 P8: with several runs every run row starts collapsed. These cases inspect RUN-42's history, so its
  // row is stored open for the initiating task (session storage, the same state a user's toggle writes).
  const runOpen=`sessionStorage.setItem('happyranch.taskRuns.open.${org}:TASK-501',${quote(JSON.stringify({'synthetic-run-42':true}))});`;
  const open=async(route)=>openPage(`${base}/orgs/${org}/${route}`,{width,height:width===390?844:900,init:`${seedLocale(actualLocale)}\nlocalStorage.setItem('happyranch.theme',${quote(actualTheme)});${runOpen}`});
  const shot=async(page,name)=>capture(page,`grouping-${name}-${actualLocale}-${width}-${actualTheme}`,{locale:actualLocale,width,theme:actualTheme,scope:'synthetic HTTP / shipping ordinary bundle'});
  if (selected.startsWith('W10')) {
    const zh = actualLocale === 'zh-CN';
    const reason = zh ? '未确认关闭' : 'Shutdown unconfirmed';
    const cleanupText = zh ? {pending:'清理待确认', exhausted:'清理尝试次数已用尽', verified:'已确认清理'}
      : {pending:'Cleanup pending', exhausted:'Cleanup attempts exhausted', verified:'Cleanup verified'};
    const group = "[...document.querySelectorAll('main section[aria-labelledby]')].find(s=>s.querySelector('h3 button')?.textContent.includes('RUN-42'))";
    const detail = "document.querySelector('main section[aria-labelledby=seqwf-v2-state]')";
    const verify = async (page, root, state, cleanup, name) => {
      const shown = text => `${root}?.innerText.includes(${quote(text)})`;
      check(name+' cleanup visible', await waitTrue(page, shown(cleanupText[cleanup]), name+' cleanup'), true);
      check(name+' outcome', await evaluate(page, shown(tr(actualLocale,'taskRuns.'+state))), true);
      check(name+' failure reason', await evaluate(page, shown(reason)), state === 'failed');
      for (const [key,text] of Object.entries(cleanupText)) check(name+' '+key, await evaluate(page, shown(text)), key === cleanup);
      check(name+' origin', await evaluate(page, shown(tr(actualLocale,'seqwf.v2.cancelOrigin.founder'))), true);
      check(name+' timing', await evaluate(page, shown(tr(actualLocale,'seqwf.v2.timingUncertain'))), state === 'failed');
      check(name+' no retry or current visit', await evaluate(page, `!${root}.querySelector('[aria-current=step]') && !${shown(tr(actualLocale,'taskRuns.retry'))}`), true);
      check(name+' fits', await evaluate(page, `${overflow} && ${root}.scrollWidth <= ${root}.clientWidth + 1`), true);
    };
    const start = ledger.length;
    for (const [state, cleanup, status = 'cancelled'] of [
      ['cancelling','pending'], ['failed','pending'], ['failed','exhausted'],
      ['cancelled','verified'], ['cancelled','pending'], ['cancelling','pending','completed'],
    ]) {
      const name = `shutdown-${state}-${cleanup}-${status}`;
      beginCase(selected+'-'+name, 'Run shutdown and native step have independent recorded facts');
      g.setShutdown(state, cleanup, status);
      let page = await open('tasks/'+g.source);
      await verify(page, group, state, cleanup, name);
      const row = `${group}.querySelector('a[href$="/tasks/TASK-4206"]').closest('li')`;
      const native = tr(actualLocale,'taskRuns.nativeStatus',{status:tr(actualLocale,'taskRuns.'+status)});
      check(name+' native status', await waitTrue(page, `${row}.innerText.includes(${quote(native)})`, 'native status'),true);
      check(name+' no false path failure', await evaluate(page, `!${group}.textContent.includes(${quote(tr(actualLocale,'taskRuns.pathFailed'))}) && !${group}.textContent.includes(${quote(tr(actualLocale,'taskRuns.pathActive'))})`), true);
      await evaluate(page,`${group}.querySelector('h3').scrollIntoView({block:'start'})`);
      await shot(page,name+'-group');
      check(name+' keyboard step link',await evaluate(page,`(()=>{const a=${row}.querySelector('a');a.scrollIntoView({block:'center'});a.focus();return a.tabIndex===0 && document.activeElement===a;})()`),true);
      await shot(page,name+'-history');
      if (state === 'failed' && cleanup === 'pending') {
        g.setRead('network-last');
        await evaluate(page,"window.dispatchEvent(new Event('visibilitychange')); true");
        check('late page error marked stale',await waitTrue(page,contains(tr(actualLocale,'taskRuns.unavailableStale')),'stale failure'),true);
        check('retained failure still visible',await evaluate(page,`${group}.innerText.includes(${quote(reason)})`),true);
        const retry = `[...document.querySelectorAll('main button')].find(b=>b.textContent===${quote(tr(actualLocale,'taskRuns.retry'))})`;
        await evaluate(page,`${retry}.closest('[role=status]').scrollIntoView({block:'center'})`);
        await shot(page,name+'-stale');
        g.setRead('ok');
        await clickSrc(page,retry);
        check('read retry restores failure',await waitTrue(page,`!${contains(tr(actualLocale,'taskRuns.unavailableStale'))} && ${group}.innerText.includes(${quote(reason)})`,'restored failure'),true);
      }
      await closePage(page);
      page = await open('workflows/runs/synthetic-run-42');
      await verify(page, detail, state, cleanup, name+' detail');
      const step = `document.querySelector('main ol a[href$="/tasks/TASK-4206"]').closest('li')`;
      check(name+' run detail native status', await waitTrue(page, `${step}.innerText.includes(${quote(tr(actualLocale,'taskRuns.'+status))})`, 'run detail native status'),true);
      check(name+' no active visit',await evaluate(page,"!document.querySelector('main [aria-current=step]')"),true);
      await evaluate(page,`${detail}.scrollIntoView({block:'center'})`);
      await shot(page,name+'-detail');
      const recorded = "document.querySelector('main section[aria-labelledby=seqwf-v2-visits] details')";
      await evaluate(page,`${recorded}.open=true`);
      const visit = `${recorded}.querySelector('a[href$="/tasks/TASK-4206"]').closest('li')`;
      check(name+' recorded visit',await evaluate(page,`${visit}.innerText.includes(${quote(tr(actualLocale,state==='cancelling'?'taskRuns.cancelling':'taskRuns.cancelled'))}) && !${visit}.innerText.includes(${quote(tr(actualLocale,'seqwf.activeNow'))})`), true);
      await evaluate(page,`${visit}.scrollIntoView({block:'center'})`);
      await shot(page,name+'-visit');
      if (state === 'failed' && cleanup === 'exhausted') {
        g.details.find(d=>d.run.run_number===42).run.cancellation.cleanup='verified';
        await cdp.send('Page.reload',{},page.sessionId);
        await verify(page,detail,state,'verified',name+' late proof');
        await evaluate(page,`${detail}.scrollIntoView({block:'center'})`);
        check('late proof keeps native cancellation',await waitTrue(page,`${step}.innerText.includes(${quote(tr(actualLocale,'taskRuns.cancelled'))})`,'late step'),true);
        await shot(page,name+'-released');
      }
      await closePage(page);
      check('shutdown views issue no workflow mutations',ledger.slice(start).some(r=>r.method!=='GET'&&r.path.includes('/workflows/')),false);
      endCase();
    }
    const labels={queued:'taskRuns.queued',executing:'taskRuns.executing',finishing:'taskRuns.finishing',cancelling:'taskRuns.cancelling',cancelled:'taskRuns.cancelled',completed:'taskRuns.completed',failed:'taskRuns.failed',loopback:'taskRuns.executing','initiator-finished':'taskRuns.completed',paused:'taskRuns.paused','two-held':'taskRuns.heldMany'};
    for(const [state,key] of Object.entries(labels)) {
      beginCase(selected+'-'+state,'Recorded run state stays independent of native task state');
      g.set(state);const page=await open(`tasks/${g.source}`);
      await waitTrue(page,contains('RUN-42'),'state group');
      const group="[...document.querySelectorAll('main section[aria-labelledby]')].find(s=>s.querySelector('h3 button')?.textContent.includes('RUN-42'))";
      check(state+' displayed',await evaluate(page,['paused','two-held'].includes(state)?contains(tr(actualLocale,key,{count:2})):`${group}.textContent.includes(${quote(tr(actualLocale,key))})`),true);
      check(state+' carrier absent',await evaluate(page,noCarrier),true);
      check(state+' responsive',await evaluate(page,overflow),true);
      if(['queued','executing','finishing','cancelling'].includes(state))check('headline names node and actual visit',await evaluate(page,`${group}.textContent.includes(${quote(tr(actualLocale,'taskRuns.nowVisit',{node:tr(actualLocale,'taskRuns.roleQA'),count:6}))})`),true);
      if(state==='loopback')check('loop-back headline names Developer visit 5',await evaluate(page,`${group}.textContent.includes(${quote(tr(actualLocale,'taskRuns.nowVisit',{node:tr(actualLocale,'taskRuns.roleDeveloper'),count:5}))})`),true);
      if(state==='failed')check('recorded failure cause',await evaluate(page,`${group}.textContent.includes('Synthetic QA failure cause')`),true);
      if(['completed','initiator-finished'].includes(state))check('completed summary counts visits and returns',await evaluate(page,`${group}.textContent.includes(${quote(tr(actualLocale,'taskRuns.visitCount',{count:7}))}) && ${group}.textContent.includes(${quote(tr(actualLocale,'taskRuns.returnCount',{count:1}))})`),true);
      await evaluate(page,`${group}.scrollIntoView({block:'center'})`);await shot(page,'state-'+state);
      await closePage(page);endCase();
    }
    return;
  }
  if (selected.startsWith('W11')) { await runV4FixCases(h,{f:g,selected,actualLocale,width,open,shot,contains,overflow,noCarrier}); return; }
  beginCase(selected+'-shutdown-step','Cancelled visit linked to failed run');
  g.setShutdown('failed','pending');
  const stepPage=await open('tasks/TASK-4206');
  check('step banner reason',await waitTrue(stepPage,contains(actualLocale==='zh-CN'?'未确认关闭':'Shutdown unconfirmed'),'shutdown step banner'),true);
  check('step, run, cleanup',await evaluate(stepPage,`${contains(tr(actualLocale,'taskRuns.cancelled'))} && ${contains(tr(actualLocale,'taskRuns.failed'))} && ${contains(tr(actualLocale,'seqwf.v2.cleanup.pending'))} && ${overflow} && ${noCarrier}`),true);
  check('step links failed run',await evaluate(stepPage,`Boolean(document.querySelector('nav a[href$="/workflows/runs/synthetic-run-42"]'))`),true);
  await shot(stepPage,'shutdown-step');
  await closePage(stepPage); endCase();
  beginCase(selected,'THR336 carrier-free grouping, attempts, breadcrumb, fallback, focus and responsive layout');
  const from=ledger.length;
  g.set('held');
  let page=await open(`tasks/${g.source}`);
  await waitTrue(page,contains('RUN-42'),'held groups mounted');
  await waitTrue(page,contains(tr(actualLocale,'taskRuns.repeat2')),'repeat visit label');
  check('no carrier in initiator sections/links',await evaluate(page,noCarrier),true);
  // THR-424 P8: runs sit where their carrier sits in the recall children (recorded order), not newest first.
  check('runs in recorded carrier order and all groups',await evaluate(page,`[...document.querySelectorAll('main h3 button[aria-expanded]')].map(b=>b.textContent.match(/RUN-\\d+/)?.[0])`),['RUN-42','RUN-43','RUN-40','RUN-3']);
  check('every QA attempt retained',await evaluate(page,`[...document.querySelectorAll('main ol[aria-label] > li')].filter(n=>n.textContent.includes('TASK-4205')||n.textContent.includes('TASK-4206')).length`),2);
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
  check('several runs: unopened rows start collapsed',await evaluate(page,`[...document.querySelectorAll('main h3 button')].filter(b=>b.textContent.includes('RUN-40')||b.textContent.includes('RUN-3')).every(b=>b.getAttribute('aria-expanded')==='false')`),true);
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
  // Round-3 finding 1: a 64-hex visit task ID must not widen the task column. The card is overflow-hidden, so the
  // document check above cannot see clipping; measure the expanded row, its link and each column directly.
  const legacyGroup="[...document.querySelectorAll('main section[aria-labelledby]')].find(s=>s.querySelector('h3 button')?.textContent.includes('RUN-3'))";
  const legacyLayout=await evaluate(page,`(()=>{const s=${legacyGroup},card=s.parentElement,li=s.querySelector(${quote(`ol[aria-label="${tr(actualLocale,'taskRuns.visitsCaption',{run:'RUN-3'})}"] > li`)}),a=li?.querySelector('a[title^="TASK-SEQ-seq-visit-"]');
    if(!a)return {present:false};const c=card.getBoundingClientRect(),r=li.getBoundingClientRect(),l=a.getBoundingClientRect(),label=a.querySelector('.truncate');
    return {present:true,linkInCard:l.left>=c.left-1&&l.right<=c.right+1,linkInRow:l.left>=r.left-1&&l.right<=r.right+1,linkHeight:l.height>=44,
      truncatedInLink:label.scrollWidth>label.clientWidth&&label.getBoundingClientRect().right<=l.right+1,
      title:a.title==='TASK-SEQ-seq-visit-'+'8f'.repeat(32),href:a.getAttribute('href').endsWith('/tasks/TASK-SEQ-seq-visit-'+'8f'.repeat(32)),
      cardContained:card.scrollWidth<=card.clientWidth+1};})()`);
  check('legacy long-ID row rendered',legacyLayout.present,true);
  check('long-ID link inside card and row, 44px, truncated in link, full title/href',legacyLayout,{present:true,linkInCard:true,linkInRow:true,linkHeight:true,truncatedInLink:true,title:true,href:true,cardContained:true});
  // Every expanded visit row: the node label stays on one line and, on the wide layout, each cell starts under its header.
  const columns=await evaluate(page,`(()=>{const out=[];for(const ol of document.querySelectorAll('main section[aria-labelledby] ol[aria-label]')){
    const header=ol.previousElementSibling,wide=!!header&&getComputedStyle(header).display==='grid',h=wide?[...header.children].map(x=>x.getBoundingClientRect()):[];
    for(const li of ol.children){if(!li.querySelector(':scope > div.row-start-1'))continue;
      const node=li.querySelector(':scope > div.col-start-2.row-start-1'),who=li.querySelector(':scope > div.row-start-2'),what=li.querySelector(':scope > div.row-start-3'),task=li.querySelector(':scope > div.row-start-4');
      const label=node.querySelector('span.block'),rg=document.createRange();rg.selectNodeContents(label);
      const lines=new Set([...rg.getClientRects()].map(x=>Math.round(x.top))).size,n=node.getBoundingClientRect(),w=who.getBoundingClientRect(),o=what.getBoundingClientRect(),t=task.getBoundingClientRect();
      const near=(x,y)=>Math.abs(x-y)<=2;
      out.push({row:li.textContent.slice(0,40),lines,aligned:wide?near(n.left,h[1].left)&&near(w.left,h[2].left)&&near(o.left,h[3].left)&&near(t.right,h[4].right)
        :near(w.left,n.left)&&near(o.left,n.left)&&w.top>=n.bottom-1});}}return out;})()`);
  check('expanded visit rows measured',columns.length>0,true);
  check('node label one line and columns under their headers',columns.filter(c=>c.lines!==1||!c.aligned),[]);
  await evaluate(page,`${legacyGroup}.scrollIntoView({block:'center'})`);await shot(page,'legacy-long-id-expanded');
  await closePage(page);
  page=await open('tasks/TASK-4206');
  await waitTrue(page,contains('RUN-42'),'step breadcrumb');
  check('step links to initiator, run and QA attempt 2',await evaluate(page,`Boolean(document.querySelector('main nav[aria-label] a[href$="/tasks/TASK-501"]')) && ${contains(tr(actualLocale,'taskRuns.attempt',{count:2}))}`),true);
  check('native failure stays separate from held run',await evaluate(page,`${contains(tr(actualLocale,'taskRuns.failed'))} && ${contains(tr(actualLocale,'taskRuns.held'))}`),true);
  check('no carrier on step detail',await evaluate(page,noCarrier),true);
  check('step page no overflow',await evaluate(page,overflow),true);
  await shot(page,'step-held');await closePage(page);
  // THR-424 v4: the Runs list sub-tab is removed (it redirects to Workflows); the run detail remains.
  for(const route of ['workflows/runs/synthetic-run-42']){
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
    const expected=mode==='loading'?'taskRuns.loading':'taskRuns.unavailableTitle';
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

/** THR-424 v4 review fixes (TASK-21690 findings 1-7), driven by the run-view@2 fixture facts above. */
async function runV4FixCases(h,{f:g,selected,actualLocale,width,open,shot,contains,overflow,noCarrier}) {
  const {evaluate,waitTrue,check,beginCase,endCase,tr,ledger,closePage}=h;
  const L=(key,params)=>tr(actualLocale,key,params);
  const group=run=>`[...document.querySelectorAll('main section[aria-labelledby]')].find(s=>s.querySelector('h3 button')?.textContent.includes(${quote(run)}))`;
  // P8: a run row also has a path strip list; select the visit list by its caption.
  const rows=run=>`[...${group(run)}.querySelectorAll(${quote(`ol[aria-label="${L('taskRuns.visitsCaption',{run})}"] > li`)})]`;
  const has=(scope,text)=>`${scope}.textContent.includes(${quote(text)})`;
  const contained=`${overflow} && [...document.querySelectorAll('main section[aria-labelledby]')].every(s=>s.scrollWidth<=s.clientWidth+1)`;
  const refresh=`window.dispatchEvent(new Event('visibilitychange')); true`;
  const from=ledger.length;
  const steps=async(id,what,body)=>{beginCase(`${selected}-${id}`,what);await body();endCase();};
  // Visit 6 (refused return, null outcome): explicit No outcome, the native status only as a labelled neutral fact,
  // no success colour (accent classes) and no bare native "Completed" badge in the row.
  const noOutcomeRow=row=>`(r=>${has('r',L('taskRuns.noOutcome'))} && ${has('r',L('taskRuns.nativeStatus',{status:L('taskRuns.completed')}))}
    && !r.querySelector('.bg-accent-soft, .text-accent-text') && ![...r.querySelectorAll('*')].some(e=>e.textContent.trim()===${quote(L('taskRuns.completed'))}))(${row})`;

  await steps('repeat','F3: visit ordinal from the per-node attempt; revision is a separate indicator',async()=>{
    g.set('held');const page=await open(`tasks/${g.source}`);
    await waitTrue(page,contains('RUN-42'),'held run');
    await waitTrue(page,`${rows('RUN-42')}.length===6`,'six visits');
    check('develop second visit: Second visit + Revision 1',await evaluate(page,`(r=>${has('r[2]',L('taskRuns.repeat2'))} && ${has('r[2]',L('taskRuns.revision',{count:1}))})(${rows('RUN-42')})`),true);
    check('review second visit keeps Second visit, no revision',await evaluate(page,`(r=>${has('r[3]',L('taskRuns.repeat2'))} && !${has('r[3]',L('taskRuns.revision',{count:1}))})(${rows('RUN-42')})`),true);
    check('QA retry keeps Second visit',await evaluate(page,`(r=>${has('r[5]',L('taskRuns.repeat2'))})(${rows('RUN-42')})`),true);
    check('F7 node-task links are at least 44px tall',await evaluate(page,`[...document.querySelectorAll('main ol[aria-label] > li a[href*="/tasks/TASK-42"]')].every(a=>a.getBoundingClientRect().height>=44)`),true);
    // Handoff item 7: at 1024px each visit's task link sits beneath its reasons (outcome cell), not beside the node.
    if (width===1024) check('1024px: each visit task link sits below its outcome and reasons',await evaluate(page,`(r=>r.length>0 && r.every(li=>{const a=li.querySelector('a[href*="/tasks/"]');if(!a)return true;const cells=[...li.children].filter(e=>e.tagName==='DIV');return a.getBoundingClientRect().top>=cells[2].getBoundingClientRect().bottom-1;}))(${rows('RUN-42')})`),true);
    check('contained, no overflow',await evaluate(page,contained),true);
    await evaluate(page,`${group('RUN-42')}.scrollIntoView({block:'start'})`);await shot(page,'v4-repeat-revision');await closePage(page);
  });
  await steps('limit','F2: refused return shows the requested destination, not started, with no successor',async()=>{
    g.set('limit');const page=await open(`tasks/${g.source}`);
    // Wait on the hold facts the row renders now (P1 cause + per-destination counter) and require them.
    const limitHeld=`${has(group('RUN-42'),L('seqwf.v2.cause.revisionLimitExhausted'))} && ${has(group('RUN-42'),L('taskRuns.returnsUsed',{node:L('taskRuns.roleDeveloper'),used:2,limit:2}))}`;
    check('limit hold rendered (cause and return counter)',await waitTrue(page,limitHeld,'limit hold'),true);
    const requested=L('taskRuns.returnRequested',{node:L('taskRuns.roleDeveloper')});
    check('sixth visit shows requested destination',await evaluate(page,`(r=>r.length===6 && ${has('r[5]',requested)})(${rows('RUN-42')})`),true);
    check('per-destination counter and cancel-only copy',await evaluate(page,`${has(group('RUN-42'),L('taskRuns.returnsUsed',{node:L('taskRuns.roleDeveloper'),used:2,limit:2}))} && !${has(group('RUN-42'),L('taskRuns.recovery'))}`),true);
    check('held visit 6: No outcome, labelled native status, no success colour',await waitTrue(page,noOutcomeRow(`${rows('RUN-42')}[5]`),'held visit 6 no outcome'),true);
    check('develop third visit: Third visit + Revision 2',await evaluate(page,`(r=>${has('r[4]',L('taskRuns.repeat3'))} && ${has('r[4]',L('taskRuns.revision',{count:2}))})(${rows('RUN-42')})`),true);
    check('contained, no overflow',await evaluate(page,contained),true);
    await evaluate(page,`${group('RUN-42')}.scrollIntoView({block:'start'})`);await shot(page,'v4-limit-requested');await closePage(page);
  });
  await steps('limit-cancelled','F2: the requested return stays visible after cancellation',async()=>{
    g.set('limit-cancelled');const page=await open(`tasks/${g.source}`);
    await waitTrue(page,contains('RUN-42'),'cancelled run');
    await evaluate(page,`(b=>{if(b.getAttribute('aria-expanded')==='false')b.click();})(${group('RUN-42')}.querySelector('h3 button'))`);
    await waitTrue(page,`${rows('RUN-42')}.length===6`,'six visits');
    check('requested return after cancel',await evaluate(page,has(`${rows('RUN-42')}[5]`,L('taskRuns.returnRequested',{node:L('taskRuns.roleDeveloper')}))),true);
    check('cancelled visit 6: still No outcome, labelled native status, no success colour',await waitTrue(page,noOutcomeRow(`${rows('RUN-42')}[5]`),'cancelled visit 6 no outcome'),true);
    // The fixture's cancel control is by s3_manager, RUN-42's initiating manager (initiator_agent_id).
    check('cancelled by initiating manager (actor named, owner is the initiating manager)',await evaluate(page,`${has(group('RUN-42'),L('taskRuns.cancelledBy',{agent:'s3_manager'}))} && ${has(group('RUN-42'),L('taskRuns.owner',{agent:'s3_manager'}))}`),true);
    check('cancelled note keeps earlier findings',await evaluate(page,has(group('RUN-42'),L('taskRuns.cancelledNote'))),true);
    check('contained, no overflow',await evaluate(page,contained),true);
    await evaluate(page,`${group('RUN-42')}.scrollIntoView({block:'start'})`);await shot(page,'v4-limit-cancelled');await closePage(page);
  });
  for (const [state,key] of [['queued','taskRuns.queued'],['executing','taskRuns.executing'],['finishing','taskRuns.finishing']]) await steps(state,'F5: recorded progress label kept alongside node and visit',async()=>{
    g.set(state);const page=await open(`tasks/${g.source}`);
    await waitTrue(page,contains('RUN-42'),state);
    const headline=`${L('taskRuns.nowVisit',{node:L('taskRuns.roleQA'),count:6})} · ${L(key)}`;
    check(state+' headline',await evaluate(page,has(group('RUN-42'),headline)),true);
    check(state+' current visit row',await evaluate(page,has(`${rows('RUN-42')}[5]`,L(key))),true);
    check('contained, no overflow',await evaluate(page,contained),true);
    await evaluate(page,`${group('RUN-42')}.scrollIntoView({block:'start'})`);await shot(page,'v4-progress-'+state);await closePage(page);
  });
  await steps('no-recovery','F6: hold guidance is cancel-only when no recovery allowance remains',async()=>{
    g.set('no-recovery');const page=await open(`tasks/${g.source}`);
    check('timeout hold rendered (P1 cause)',await waitTrue(page,has(group('RUN-42'),L('seqwf.v2.cause.taskTimedOutWithoutResult')),'timeout hold'),true);
    check('no retry/rebrief/reassign promise',await evaluate(page,`!${has(group('RUN-42'),L('taskRuns.recovery'))} && ${has(group('RUN-42'),L('taskRuns.recoveryExhausted',{agent:'\u0000'}).split('\u0000')[0])}`),true);
    await evaluate(page,`${group('RUN-42')}.scrollIntoView({block:'start'})`);await shot(page,'v4-no-recovery');await closePage(page);
    g.set('held');const ok=await open(`tasks/${g.source}`);
    await waitTrue(ok,contains('RUN-42'),'held with allowances');
    check('allowances left: qualified copy',await evaluate(ok,`${has(group('RUN-42'),L('taskRuns.recovery'))} && !${has(group('RUN-42'),L('taskRuns.recoveryExhausted',{agent:'\u0000'}).split('\u0000')[0])}`),true);
    await evaluate(ok,`${group('RUN-42')}.scrollIntoView({block:'start'})`);await shot(ok,'v4-recovery-qualified');await closePage(ok);
  });
  await steps('detail-unavailable','F4: a 409 run detail shows only the fixed message, Retry and plain native steps',async()=>{
    g.set('held','detail-unavailable');const page=await open(`tasks/${g.source}`);
    await waitTrue(page,contains(L('taskRuns.unavailableRun')),'run unavailable');
    check('no workflow name or RUN number',await evaluate(page,`!${contains('RUN-4')} && !${contains(L('taskRuns.codingName',{version:3}))}`),true);
    check('plain native step rows kept',await evaluate(page,contains('TASK-4206')),true);
    check('Retry present',await evaluate(page,`[...document.querySelectorAll('main button')].some(b=>b.textContent===${quote(L('taskRuns.retry'))})`),true);
    check('no carrier, no overflow',await evaluate(page,`${noCarrier} && ${overflow}`),true);
    // Round-3 finding 2: no card can expand, so there is no Expand all / Collapse all control.
    await waitTrue(page,`document.querySelectorAll('main [role=status]').length>=4`,'all four refused');
    check('all refused: no Expand all / Collapse all',await evaluate(page,`![...document.querySelectorAll('main button')].some(b=>[${quote(L('taskRuns.expandAllRuns'))},${quote(L('taskRuns.collapseAllRuns'))}].includes(b.textContent))`),true);
    await shot(page,'v4-detail-unavailable');await closePage(page);
  });
  await steps('detail-mixed','Expand all acts only on cards whose history loaded',async()=>{
    g.set('held','detail-mixed');const page=await open(`tasks/${g.source}`);
    await waitTrue(page,`${contains('RUN-42')} && ${contains('RUN-43')} && document.querySelectorAll('main [role=status]').length>=2`,'mixed results');
    const all=`[...document.querySelectorAll('main button')].find(b=>[${quote(L('taskRuns.expandAllRuns'))},${quote(L('taskRuns.collapseAllRuns'))}].includes(b.textContent))`;
    const state=`(b=>b?{label:b.textContent,pressed:b.getAttribute('aria-pressed'),open:[...document.querySelectorAll('main h3 button[aria-expanded]')].map(x=>x.getAttribute('aria-expanded'))}:null)(${all})`;
    // P8: with several runs only the stored-open RUN-42 starts open, so the control offers Expand all runs.
    check('one of two loaded rows open: Expand all runs, not pressed',await evaluate(page,state),{label:L('taskRuns.expandAllRuns'),pressed:'false',open:['true','false']});
    await evaluate(page,`${all}.click()`);
    check('Expand all runs opens both loaded rows',await waitTrue(page,`(s=>s&&s.label===${quote(L('taskRuns.collapseAllRuns'))}&&s.pressed==='true'&&s.open.join()==='true,true')(${state})`,'expanded'),true);
    check('refused cards keep fixed message only',await evaluate(page,`!${contains('RUN-40')} && !${contains('RUN-3')} && ${contains('TASK-4001')}`),true);
    await evaluate(page,`document.querySelector('[data-subtasks] h3').scrollIntoView({block:'start'})`);await shot(page,'v4-detail-mixed');
    await evaluate(page,`${all}.click()`);
    check('Collapse all closes only loaded cards',await waitTrue(page,`(s=>s&&s.label===${quote(L('taskRuns.expandAllRuns'))}&&s.pressed==='false'&&s.open.join()==='false,false')(${state})`,'collapsed'),true);
    await evaluate(page,`${all}.click()`);
    check('Expand all reopens them: Collapse all again',await waitTrue(page,`(s=>s&&s.label===${quote(L('taskRuns.collapseAllRuns'))}&&s.pressed==='true'&&s.open.join()==='true,true')(${state})`,'expanded'),true);
    check('contained, no overflow',await evaluate(page,contained),true);
    await closePage(page);
  });
  for (const [id,mode] of [['stale','network'],['stale-later-page','network-last']]) await steps(id,'F1: a failed refresh keeps retained runs marked stale with Unavailable + Retry',async()=>{
    g.set('held');const page=await open(`tasks/${g.source}`);
    await waitTrue(page,contains('RUN-42'),'loaded');
    g.setRead(mode);await evaluate(page,refresh);
    check(id+' stale notice',await waitTrue(page,contains(L('taskRuns.unavailableStale')),'stale notice'),true);
    check(id+' retained runs still shown',await evaluate(page,contains('RUN-42')),true);
    check('contained, no overflow',await evaluate(page,contained),true);
    await evaluate(page,`document.querySelector('[data-subtasks] h3').scrollIntoView({block:'start'})`);await shot(page,'v4-'+id);
    g.setRead('ok');
    check(id+' Retry offered',await evaluate(page,`(b=>!!b&&(b.click(),true))([...document.querySelectorAll('main button')].find(b=>b.textContent===${quote(L('taskRuns.retry'))}))`),true);
    check(id+' Retry clears stale notice',await waitTrue(page,`!${contains(L('taskRuns.unavailableStale'))} && ${contains('RUN-42')}`,'retry'),true);
    await closePage(page);
  });
  await steps('stale-empty','F1: an empty retained list after a failed refresh is Unavailable, never zero runs',async()=>{
    g.set('held');const page=await open(`tasks/${g.ordinary}`);
    await waitTrue(page,`Boolean(document.querySelector('main h1, main h2'))`,'ordinary task');
    await waitTrue(page,`!document.querySelector('main [role=status]')`,'loaded, no section');
    check('zero runs: no section',await evaluate(page,`!document.querySelector('#task-workflow-runs-heading')`),true);
    g.setRead('network');await evaluate(page,refresh);
    check('stale empty shows Unavailable + Retry',await waitTrue(page,contains(L('taskRuns.unavailableTask')),'unavailable'),true);
    check('no overflow',await evaluate(page,overflow),true);
    await shot(page,'v4-stale-empty');g.setRead('ok');await closePage(page);
  });
  check('no workflow mutations',ledger.slice(from).filter(r=>r.method!=='GET'&&r.path.includes('/workflows/')),[]);
}
