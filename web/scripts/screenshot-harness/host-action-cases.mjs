// Existing real-component screenshot venue; no copied cards or state mapper.
// From web: node scripts/screenshot-harness/host-action-cases.mjs OUTPUT NATIVE_STATUS_TRACE
import { mkdir, readFile, writeFile, unlink } from 'node:fs/promises';
import { resolve } from 'node:path';
import { createHash, randomUUID } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { gzipSync } from 'node:zlib';
import { startViteHarness, capture } from './harness.mjs';
const output = resolve(process.argv[2] ?? '');
if (!process.argv[2]) throw Error('Provide a task output directory');
if (!process.argv[3]) throw Error('Provide the actual native Main status trace');
const nativeTrace=JSON.parse(await readFile(resolve(process.argv[3]),'utf8'));
const nativeTraceSha=createHash('sha256').update(await readFile(resolve(process.argv[3]))).digest('hex');
await mkdir(output, {recursive:true});
const sourceSha = execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim();
const cases = [];
for (const addressState of ['current','changed','failed','unknown','stale']) cases.push({
  name:'address-'+addressState,snapshot:{addressState},mode:'address',
});
cases.push(
  {name:'refresh-changed',snapshot:{addressState:'changed',setup:'setup_unverified',runtime:'offline',inviteState:'unknown'},mode:'address'},
  {name:'refresh-pending',snapshot:{addressState:'changed'},command:'host.refreshHomeAddress',mode:'pending'},
  {name:'refresh-rolled-back',snapshot:{addressState:'changed'},command:'host.refreshHomeAddress',mode:'outcome',outcome:'lifecycleFailed',category:'rolled_back'},
  {name:'refresh-uncertain',snapshot:{addressState:'uncertain',setup:'runtime_unavailable',runtime:'offline',inviteState:'unknown'},mode:'address'},
  {name:'refresh-refreshing',snapshot:{addressState:'refreshing',setup:'setup_unverified',runtime:'offline',inviteState:'unknown'},mode:'address'},
  {name:'refresh-after-unknown',snapshot:{addressState:'changed',inviteState:'issued',expiresAt:'2099-01-01T00:00:00Z'},command:'host.cancelInvite',mode:'outcome',outcome:'outcomeUnknown',after:{addressState:'uncertain',setup:'setup_unverified',inviteState:'unknown',expiresAt:null}},
  {name:'refresh-current',snapshot:{addressState:'changed'},command:'host.refreshHomeAddress',mode:'final',after:{addressState:'current',setup:'ready',inviteState:'none'}},
);
const active = {inviteState:'issued',expiresAt:'2099-01-01T00:00:00Z'};
cases.push({name:'address-read-failed',snapshot:{...active,addressState:'changed'},mode:'address',readFailed:true});
const actions = [
  ['cancel','host.cancelInvite',active],
  ['renewal','host.retryPolicyRenewal',{setup:'renewal_failed',runtime:'offline',devices:null}],
  ['recover','host.recoverInvite',{inviteState:'expired'}],
  ['replace','host.replaceFailed',{setup:'failed',runtime:'offline',devices:null,canReplaceFailed:true}],
];
for (const initial of ['loading','absent','unsupported','no-current']) cases.push({name:'S0-'+initial,initial});
for (const [name,command,snapshot] of actions) {
  cases.push({name:'S1-'+name,snapshot,command,mode:'eligible'});
  cases.push({name:'S3-'+name,snapshot,command,mode:'pending'});
  for (const [outcome,category] of [
    ['permissionDenied'],['busy'],['stateChanged'],['expired'],['unavailable'],['unavailableNative'],
    ['hostStateUnrecognized','not_applicable'],['hostStateUnrecognized','unverified'],
    ['lifecycleFailed','failed'],['lifecycleFailed','refused'],['lifecycleFailed','partial_cleanup'],
    ['outcomeUnknown'],['malformed'],
  ]) cases.push({name:'S4-S5-'+name+'-'+outcome+'-'+(category??''),snapshot,command,mode:'outcome',outcome,category});
  for (const read of ['failed','stale','unknown','held']) cases.push({
    name:'S6-'+name+'-'+read,snapshot,command,mode:'read',read,
  });
  const finals = name==='replace' ? [{setup:'off',canReplaceFailed:false},{setup:'failed',canReplaceFailed:true}] : name==='renewal'
    ? [{setup:'ready',runtime:'available'},{setup:'ready',runtime:'offline'},{setup:'renewal_failed',runtime:'offline'}]
    : [{inviteState:'none'},{inviteState:'issued',expiresAt:'2099-01-01T00:00:00Z'},
      {inviteState:'cancelled'},{inviteState:'recovered'},{inviteState:'expired'}];
  for (const after of finals) cases.push({name:'S7-'+name+'-'+Object.values(after).join('-'),snapshot,command,mode:'final',after});
}
for (const canReplaceFailed of [undefined, false]) cases.push({name:'replace-not-eligible-'+canReplaceFailed,
  snapshot:{setup:'failed',runtime:'offline',canReplaceFailed},mode:'no-new-action'});
cases.push({name:'K02-pending-approval-projection',snapshot:active,pendingDevice:true,command:'host.cancelInvite',mode:'eligible'});
cases.push({name:'K02-partial-pending-retained',snapshot:active,pendingDevice:true,command:'host.cancelInvite',mode:'partial'});
cases.push({name:'K01-approved-devices',snapshot:active,devices:true,command:'host.cancelInvite',mode:'eligible'});
for (const inviteState of ['none','used','expired','unknown','recovered','cancelled','minting','encoding','pairing','refused','uncertain']) {
  cases.push({name:'K-I-'+inviteState,snapshot:{inviteState},mode:'predicate',spent:['used','expired','minting','encoding','pairing','refused','uncertain'].includes(inviteState)});
  if (['used','expired','minting','encoding','pairing','refused','uncertain'].includes(inviteState))
    cases.push({name:'I-devices-'+inviteState,snapshot:{inviteState},devices:true,mode:'predicate',spent:true});
}
for (const setup of ['off','pending','ready','paused','failed','unknown','prepared_no_receipt','failed_uncertain',
  'partial_cleanup','runtime_unavailable','setup_unverified']) cases.push({name:'P04-'+setup,snapshot:{setup,runtime:'offline'},mode:'no-renewal'});
for (const [name,command,snapshot] of actions) for (const observation of ['stale','unavailable'])
  cases.push({name:'stale-'+name+'-'+observation,snapshot:{...snapshot,observation},mode:'no-new-action'});
for (const [initial,command,snapshot] of [actions[0],actions[2]]) {
  for (const ports of ['absent','valid','malformed']) cases.push({name:'Q01-Q02-'+initial+'-'+ports,command,snapshot,ports,mode:'partial'});
  cases.push({name:'SQ1-devices-'+initial,command,snapshot,devices:true,mode:'partial'});
  cases.push({name:'SQ3-'+initial,command,snapshot,mode:'second-pending'});
  for (const [outcome,category] of [
    ['completed'],['lifecycleFailed','partial_cleanup'],['lifecycleFailed','failed'],['lifecycleFailed','refused'],
    ['outcomeUnknown'],['permissionDenied'],['stateChanged'],['hostStateUnrecognized','not_applicable'],['busy'],
  ]) cases.push({name:'SQ4-'+initial+'-'+outcome+'-'+(category??''),command,snapshot,mode:'second',outcome,category});
  for (const read of ['failed','stale','unknown','held']) cases.push({name:'SQ5-'+initial+'-'+read,command,snapshot,mode:'partial-read',read});
  for (const inviteState of ['recovered','none','cancelled']) cases.push({name:'SQ6-'+initial+'-'+inviteState,command,snapshot,mode:'second-final',after:{inviteState}});
  cases.push({name:'SQ7-close-settle-'+initial,command,snapshot,mode:'close-settle'});
}
cases.push({name:'SQ8-clean-cancel',command:'host.cancelInvite',snapshot:active,mode:'final',after:{inviteState:'cancelled'}});
cases.push({name:'SQ8-contextless',snapshot:{inviteState:'cancelled'},mode:'predicate',spent:false});
for(const [name,command,snapshot] of [actions[0],actions[2]])for(const createRefused of [false,true])
  cases.push({name:'S7-separate-create-'+name+'-'+createRefused,command,snapshot,mode:'final',
    after:{inviteState:'recovered'},create:true,createRefused});

async function browserCase(page, input) {
  const host = page.locator('[data-testid="connection-host"]');
  const tick = () => page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  const countMutations = () => page.evaluate(()=>globalThis.hostActionCase.calls.filter(x=>x.command?.startsWith('host.')&&!['host.status','host.nextDevice'].includes(x.command)).length);
  const control = command => host.locator('[data-command="'+command+'"]');
  const absent = async command => { if(await control(command).count()) throw Error(input.name+' offered '+command); };
  await page.waitForFunction(()=>globalThis.hostActionCase && typeof globalThis.hostActionCase.open==='function');
  await page.evaluate(async()=>{await document.fonts.ready;});
  if (['absent','unsupported'].includes(input.initial)) {
    await tick();
    if(await host.count())throw Error('Unsupported host role rendered');
  } else {
    await host.waitFor();
    if(!['loading','no-current'].includes(input.initial))await host.locator('h4').first().waitFor();
    if(input.initial==='no-current') {
      await host.locator('[data-testid="connection-host-read"]').waitFor();
      if(await host.locator('[data-command]').count())throw Error('Failed initial read offered a host action');
    }
  }
  if(input.mode==='eligible' && input.command)await control(input.command).waitFor();
  if(input.mode==='address') {
    const copy=input.locale==='zh-CN'?'家庭地址已更改，远程设备可能已无法连接到此主机。'
      :'Your home address changed. Remote devices may no longer be able to reach this host.';
    const notice=host.getByText(copy,{exact:true});
    if(input.snapshot.addressState==='changed')await notice.waitFor();
    else if(await notice.count())throw Error('Quiet address state rendered the changed notice');
    if(['changed','uncertain'].includes(input.snapshot.addressState))await control('host.refreshHomeAddress').waitFor();
    else await absent('host.refreshHomeAddress');
    if(await countMutations())throw Error('Address observation dispatched a mutation');
  }
  if(input.mode==='predicate') {
    await absent('host.cancelInvite');
    if(input.spent)await control('host.recoverInvite').waitFor();else await absent('host.recoverInvite');
  }
  if(input.mode==='no-renewal')await absent('host.retryPolicyRenewal');
  if(input.mode==='no-new-action')for(const command of ['host.cancelInvite','host.retryPolicyRenewal','host.recoverInvite','host.replaceFailed','host.refreshHomeAddress'])await absent(command);
  const perform = async command => {
    await control(command).focus();
    await page.keyboard.press('Enter');
    await page.waitForFunction(()=>globalThis.hostActionCase.requests.length===1);
    const pending = await control(command).getAttribute('aria-disabled');
    if(pending!=='true')throw Error('Pending mutation was actionable');
  };
  const settle = async (outcome,category,after,read) => {
    await page.evaluate(({outcome,category,after,read})=>{
      const api=globalThis.hostActionCase;
      if(after) {
        Object.assign(api.snapshot,after);
        if(after.inviteState && after.inviteState!=='issued')api.snapshot.expiresAt=null;
      }
      if(read==='failed')api.readFailure=true;
      if(read==='stale')api.snapshot.observation='stale';
      if(read==='unknown')Object.assign(api.snapshot,{setup:'paused',inviteState:'unknown'});
      if(read==='held')api.holdReads=true;
      api.settle(outcome,category);
    },{outcome,category,after,read});
    await tick();
  };
  if(input.command && input.mode!=='eligible') {
    await perform(input.command);
    if(input.mode!=='pending') {
      const partial=['partial','second','second-pending','second-final','partial-read','close-settle'].includes(input.mode);
      if(partial) {
        // Follow-up strings traverse the real parser and hook. Malformed F1
        // is applied after the initial legitimate offer.
        await page.evaluate(ports=>globalThis.hostActionCase.setPorts(ports),'absent');
        await settle('lifecycleFailed','partial_cleanup',{inviteState:'cancelled',expiresAt:null,setup:'ready'},'held');
        await page.waitForFunction(()=>globalThis.hostActionCase.reads.length>=1);
        await absent('host.recoverInvite');
        await page.evaluate(()=>globalThis.hostActionCase.status({inviteState:'cancelled',expiresAt:null},-1000));
        await absent('host.recoverInvite');
        await page.evaluate(({ports,read,raw})=>{
          const api=globalThis.hostActionCase;
          api.setPorts(ports);
          api.holdReads=read==='held';
          if(read==='held')return;
          if(read==='failed'){api.reads.shift().reject('synthetic read loss');api.readFailure=true;return;}
          if(read==='stale')api.snapshot.observation='stale';
          if(read==='unknown')api.snapshot.inviteState='unknown';
          api.releaseRead(0,raw??api.snapshot);
        },{ports:input.ports??'absent',read:input.mode==='partial-read'?input.read:null,raw:input.nativeCancelledRaw});
        await tick();
        const qualified=input.ports!=='malformed' && input.mode!=='partial-read';
        if(qualified) {
          if(await control('host.recoverInvite').count()!==1)throw Error('QF2 partial plus fresh cancelled must offer Recover');
          await control('host.recoverInvite').waitFor();
          const expected=input.locale==='zh-CN'?'邀请已取消；密钥清理尚未确认':'Invitation cancelled; key cleanup unverified';
          if(!(await host.innerText()).includes(expected))throw Error('Lost combined partial/cancelled state');
        } else await absent('host.recoverInvite');
        if(['second','second-pending','second-final','close-settle'].includes(input.mode)) {
          await perform('host.recoverInvite');
          if(input.mode==='close-settle') {
            await page.keyboard.press('Escape');await host.waitFor({state:'detached'});
            await settle('lifecycleFailed','partial_cleanup',{inviteState:'cancelled',expiresAt:null});
            await page.evaluate(()=>globalThis.hostActionCase.open());
            await control('host.recoverInvite').waitFor();
          } else if(input.mode!=='second-pending') {
            await settle(input.mode==='second-final'?'completed':input.outcome,input.category,input.after);
            await tick();
            if(input.after && input.after.inviteState!=='cancelled')await absent('host.recoverInvite');
            else await control('host.recoverInvite').waitFor();
          }
        }
      } else {
        await settle(input.mode==='outcome'?input.outcome:'completed',input.category,input.after,input.mode==='read'?input.read:null);
      }
    }
  }
  if(input.create) {
    await page.evaluate(refused=>{globalThis.hostActionCase.createRefused=refused;},input.createRefused);
    await control('host.createInvite').focus();await page.keyboard.press('Enter');await tick();
  }
  if(input.name==='refresh-current') {
    const copy=input.locale==='zh-CN'?'家庭地址已是最新。请创建新邀请，并复制到远程设备。'
      :'The home address is up to date. Create a new invite and copy it to your remote device.';
    await host.getByText(copy,{exact:true}).waitFor();
    await control('host.createInvite').waitFor();
    await absent('host.refreshHomeAddress');
  }
  if(input.name==='refresh-after-unknown')await control('host.refreshHomeAddress').waitFor();
  if(input.name==='refresh-rolled-back')await host.getByText(input.locale==='zh-CN'
    ?'已保留原地址。你可以再次尝试刷新。':'The old address was kept. You can try refreshing again.',{exact:true}).waitFor();
  const mutations=await countMutations();
  const expected=(input.command && input.mode!=='eligible' ? (['second','second-pending','second-final','close-settle'].includes(input.mode)?2:1) : 0)+(input.create?1:0);
  if(mutations!==expected)throw Error('Unexpected mutation ledger: '+mutations+' expected '+expected);
  if(await host.count() && input.initial!=='loading') {
    const before=await countMutations();
    await page.evaluate(()=>{globalThis.hostActionCase.focusOwner=document.activeElement;});
    // Locale changes keep the same native owner and issue no mutation.
    await page.evaluate(locale=>globalThis.hostActionCase.locale(locale==='en'?'zh-CN':'en'),input.locale);
    await tick();
    if(!await page.evaluate(()=>globalThis.hostActionCase.focusOwner===document.activeElement))throw Error('Locale lost current focus');
    await page.evaluate(locale=>globalThis.hostActionCase.locale(locale),input.locale);
    await tick();
    if(await countMutations()!==before)throw Error('Locale replayed a mutation');
    // Closing/switching unmounts the actual dialog body, as DesktopDialogs does.
    await page.keyboard.press('Escape');await host.waitFor({state:'detached'});
    await page.evaluate(()=>globalThis.hostActionCase.open());
    await host.waitFor();await tick();
    if(await countMutations()!==before)throw Error('Reopen replayed a mutation');
  }
  const check=host.getByRole('button',{name:input.locale==='zh-CN'?'重新检查':'Check again',exact:true}).first();
  if(input.readFailed) {
    await check.waitFor();
    await page.evaluate(()=>{globalThis.hostActionCase.readFailure=true;});
  }
  if(await check.count() && !['pending','second-pending'].includes(input.mode)) {
    const before=await countMutations();
    const calls=await page.evaluate(()=>globalThis.hostActionCase.calls.length);
    await check.focus();await page.keyboard.press('Enter');await tick();
    if(await countMutations()!==before)throw Error('Check again dispatched a mutation');
    if(!await page.evaluate(before=>globalThis.hostActionCase.calls.slice(before).every(x=>x.command==='host.status'),calls))throw Error('Check again was not read-only');
    if(input.readFailed) {
      if(!await page.evaluate(before=>globalThis.hostActionCase.calls.slice(before).some(x=>x.command==='host.status'),calls))
        throw Error('Failed reread case never dispatched host.status');
      const copy=input.locale==='zh-CN'?'家庭地址已更改，远程设备可能已无法连接到此主机。'
        :'Your home address changed. Remote devices may no longer be able to reach this host.';
      await host.getByText(copy,{exact:true}).waitFor({state:'detached'});
      await host.locator('h4').first().waitFor();
    }
  }
  const metrics=await page.evaluate(scale=>{
    const textOwners=()=>{
      const owners=new Set();
      const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
      while(walker.nextNode()) {
        const text=walker.currentNode,owner=text.parentElement;
        if(!text.textContent.trim()||!owner?.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))continue;
        const range=document.createRange();range.selectNodeContents(text);
        // Include rendered text below the scroll viewport; exclude hidden text.
        if(Array.from(range.getClientRects()).some(rect=>rect.width>0&&rect.height>0))owners.add(owner);
      }
      return Array.from(owners);
    };
    // Snapshot before any writes, including nested owners that inherit font size.
    const baseline=new Map(textOwners().map(node=>[node,{
      before:parseFloat(getComputedStyle(node).fontSize),line:parseFloat(getComputedStyle(node).lineHeight),
    }]));
    const measurements=Array.from(baseline,([node,values])=>({node,...values}));
    if(scale===2)for(const {node,before,line} of measurements) {
      node.style.fontSize=before*2+'px';node.style.lineHeight=(Number.isFinite(line)?line*2:before*2.9)+'px';
    }
    // Rediscover independently of the scaling list so omissions cannot pass.
    return textOwners().map(node=>{
      const before=baseline.get(node)?.before,after=parseFloat(getComputedStyle(node).fontSize);
      return {tag:node.tagName,testId:node.dataset.testid??null,noticeTone:node.dataset.tone??null,
        text:Array.from(node.childNodes).filter(child=>child.nodeType===Node.TEXT_NODE)
          .map(child=>child.textContent).join('').trim(),before,after,ratio:after/before};
    });
  },input.scale);
  const unscaled=metrics.filter(x=>!Number.isFinite(x.ratio)||Math.abs(x.ratio-input.scale)>0.02);
  if(!metrics.length||unscaled.length)throw Error('Visible text owner scaling failed: '+JSON.stringify({case:input.name,scale:input.scale,unscaled}));
  if(await host.count()) {
    const recover=control('host.recoverInvite');
    if(await recover.count()) {await recover.focus();await recover.scrollIntoViewIfNeeded();}
    const heading=host.locator('h4').first();if(await heading.count())await heading.scrollIntoViewIfNeeded();
    for(const button of await host.getByRole('button').all()) {
      await button.scrollIntoViewIfNeeded();
      const box=await button.boundingBox();
      if(!box||box.width<24||box.height<24||box.x<0||box.x+box.width>input.viewport[0]
          ||box.y<0||box.y+box.height>input.viewport[1])throw Error('Clipped recovery control');
    }
    if(await heading.count())await heading.evaluate(el=>el.scrollIntoView({block:'start',inline:'nearest'}));
    const partialTitle=input.locale==='zh-CN'?'邀请已取消；密钥清理尚未确认':'Invitation cancelled; key cleanup unverified';
    if((await host.innerText()).includes(partialTitle) && await recover.count()) {
      for(const node of [heading,recover,host.getByRole('button',{name:input.locale==='zh-CN'?'重新检查':'Check again',exact:true}).first()]) {
        const box=await node.boundingBox();
        if(!box||box.y<0||box.y+box.height>input.viewport[1])throw Error('Combined partial heading/Recover/Check again is clipped');
      }
    }
  }
  if(input.mode==='address' && input.snapshot.addressState==='changed' && !input.readFailed) {
    const copy=input.locale==='zh-CN'?'家庭地址已更改，远程设备可能已无法连接到此主机。'
      :'Your home address changed. Remote devices may no longer be able to reach this host.';
    const notice=host.getByText(copy,{exact:true});
    await notice.scrollIntoViewIfNeeded();
    const box=await notice.boundingBox();
    if(!box||box.x<0||box.x+box.width>input.viewport[0]||box.y<0||box.y+box.height>input.viewport[1])
      throw Error('Address notice is clipped');
  }
  if(input.readFailed) {
    const copy=input.locale==='zh-CN'?'家庭地址已更改，远程设备可能已无法连接到此主机。'
      :'Your home address changed. Remote devices may no longer be able to reach this host.';
    if(await host.getByText(copy,{exact:true}).count())throw Error('Failed re-read retained a current address notice');
  }
  const evidence=await page.evaluate(()=>{
    const api=globalThis.hostActionCase, host=document.querySelector('[data-testid="connection-host"]');
    return {text:host?.textContent??'',controls:host?Array.from(host.querySelectorAll('button')).map(x=>({text:x.textContent,command:x.dataset.command,disabled:x.getAttribute('aria-disabled')})):[],
      ledger:api.calls,networkAttempts:api.forbiddenNetwork,focus:document.activeElement?.textContent?.slice(0,100)};
  });
  if(evidence.networkAttempts)throw Error('Fixture attempted runtime HTTP');
  if(evidence.text.includes('SYNTHETIC_PRIVATE_CANARY'))throw Error('Raw diagnostic reached the DOM');
  if(input.pendingDevice && !evidence.text.includes('Requesting laptop'))throw Error('The supplied pending request disappeared');
  if(input.devices && !['pending','second-pending','partial-read'].includes(input.mode) && input.ports!=='malformed') {
    const list=host.locator('[data-testid="connection-host-devices"]');
    if(await list.getByRole('listitem').count()!==1 || !(await list.innerText()).includes('Approved laptop'))
      throw Error('The supplied approved-device list or selection was changed');
  }
  if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Horizontal overflow');
  return {case:input.name,locale:input.locale,viewport:input.viewport,scale:input.scale,metrics,...evidence};
}

const vite=await startViteHarness({importPath:'/scripts/screenshot-harness/host-action-fixture.tsx',exportName:'HostActionCases',render:'<HostActionCases/>'});
const manifest=[];
const proof=process.env.HOST_ACTION_CASE_PROOF==='1';
const filter=process.env.HOST_ACTION_CASE_FILTER?.split(',');
const selected=filter?cases.filter(x=>filter.includes(x.name)):proof?cases.filter(x=>['Q01-Q02-cancel-valid','Q01-Q02-recover-valid','SQ8-contextless','S1-renewal'].includes(x.name)):cases;
try {
  for(const item of selected)for(const locale of proof?['en']:['en','zh-CN'])
    for(const theme of proof?['light']:['light','dark'])
      for(const [viewport,scale] of proof?[[[760,560],2]]:[[[760,560],2],[[390,844],1],[[1440,900],1]]) {
        const name=[item.name,locale,theme,viewport.join('x'),scale+'x'].join('-');
        let file=resolve(output,name+'.png');
        const evidence=resolve(output,name+'.txt');
        const produced=item.name.startsWith('Q01-Q02-') && item.ports!=='malformed'
          ? nativeTrace.find(row=>row.case==='ready-0-'+(item.ports==='valid'?'valid':'absent')) : null;
        if(item.name.startsWith('Q01-Q02-') && item.ports!=='malformed' && !produced)throw Error('Missing actual cancelled Main wire');
        const input={...item,locale,theme,viewport,scale,nativeCancelledRaw:produced?.raw};
        // Initial valid observation is required before Q's post-terminal F1 variants.
        const bootstrap={...input,ports:input.mode==='partial'?'absent':input.ports};
        await capture({url:vite.url(theme)+'&case='+encodeURIComponent(JSON.stringify(bootstrap)),out:file,viewport,
          appTheme:false,session:'ha-'+randomUUID(),prepEvidence:evidence,settleMs:0,
          prep:[['run-code','async page => ('+browserCase.toString()+')(page,'+JSON.stringify(input)+')']]});
        const bytes=await readFile(file);
        if(bytes.length>1024*1024) {
          await writeFile(file+'.gz',gzipSync(bytes));await unlink(file);file+='.gz';
        }
        manifest.push({name,file,evidence,sourceSha,nativeTraceSha,case:item.name,locale,theme,viewport,scale,
          sha256:createHash('sha256').update(bytes).digest('hex')});
        const record=JSON.stringify(manifest,null,2)+'\n';
        if(Buffer.byteLength(record)>1024*1024) {
          await writeFile(resolve(output,'manifest.json.gz'),gzipSync(record));
          await unlink(resolve(output,'manifest.json')).catch(error=>{if(error.code!=='ENOENT')throw error;});
        } else await writeFile(resolve(output,'manifest.json'),record);
      }
} finally {await vite.stop();}
