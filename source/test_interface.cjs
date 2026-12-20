// Runs the actual UI script with a minimal DOM adapter and the actual local HTTP backend.
// Checks event wiring and state transitions; does not validate browser rendering.
const fs=require('fs'), vm=require('vm'), cp=require('child_process'), assert=require('assert'), os=require('os'), path=require('path');
const root=fs.mkdtempSync(path.join(os.tmpdir(),'novel-ui-'));
const proc=cp.spawn(process.env.PYTHON || 'python3',[path.join(__dirname,'novel.py'),'--no-browser','--data-dir',path.join(root,'data')]);
const elements=new Map();
class Element {
 constructor(tag){this.tagName=tag;this.value='';this.textContent='';this.children=[];this.dataset={};this.checked=false;this.disabled=false;this.open=false;this.style={};this.offsetTop=0;this.clientWidth=600;this.clientHeight=400;this.scrollTop=0;}
 set value(v){this._value=String(v);} get value(){return this._value;}
 append(...items){this.children.push(...items);}
 replaceChildren(...items){this.children=items;}
 set innerHTML(html){this.children=parse(html);}
 get options(){return this.children;}
 querySelectorAll(selector){let result=[];const visit=e=>{if(selector==='button'&&e.tagName==='button')result.push(e);if(selector==='input:checked'&&e.tagName==='input'&&e.checked)result.push(e);for(const c of e.children||[])visit(c);};for(const c of this.children)visit(c);return result;}
 setAttribute(name,value){this[name]=value;} removeAttribute(name){delete this[name];} focus(){} setSelectionRange(start,end){this.selectionStart=start;this.selectionEnd=end;} scrollIntoView(){} showModal(){this.open=true;} close(){this.open=false;this.style={};this.offsetTop=0;this.clientWidth=600;this.clientHeight=400;this.scrollTop=0;} remove(){} click(){if(!this.disabled)return this.onclick?.();}
}
function parse(html){let out=[];for(const m of html.matchAll(/<([a-z][a-z0-9]*)[^>]*\bid="([^"]+)"[^>]*>/g)){const e=new Element(m[1]);e.id=m[2];e.open=/\sopen(?:\s|>)/.test(m[0]);elements.set(e.id,e);out.push(e);if(e.tagName==='select'){const o=new Element('option');e.children.push(o);}}return out;}
const html=cp.execFileSync(process.env.PYTHON || 'python3',[path.join(__dirname,'page.py')],{encoding:'utf8'});parse(html);
const docEvents=new Map();
const document={addEventListener:(name,fn)=>docEvents.set(name,fn),documentElement:new Element("html"),getElementById:id=>elements.get(id)||null,createElement:tag=>new Element(tag),querySelectorAll:()=>[...elements.values()].filter(e=>['textarea','input'].includes(e.tagName)),body:new Element('body')};
document.documentElement.style.setProperty = function(name,value){ this[name]=value; };
let url='', modelServer=null, modelCalls=0, reviewCalls=0, reviewMode='retry', readerFail=false, allowConfirm=true, confirmations=[], routes=[], paints=0;
const intervals=[];
const ctx=vm.createContext({document,TextDecoder,TextEncoder,crypto:require('crypto').webcrypto,localStorage:{getItem:()=>null,setItem:()=>{}},console,URL,URLSearchParams,Blob,setTimeout,clearTimeout,setInterval:(fn,ms)=>{const id=setInterval(fn,ms);intervals.push(id);return id;},clearInterval,requestAnimationFrame:fn=>setTimeout(()=>{paints++;fn();},0),getComputedStyle:()=>({}),confirm:message=>{confirmations.push(message);return allowConfirm;},window:{addEventListener:()=>{}},fetch:async(route,config={})=>{routes.push({route,body:elements.get("body").value,paints});return fetch(new URL(route,url),{...config,headers:{...config.headers,Origin:new URL(url).origin}});}});
function run(code){return vm.runInContext(code,ctx);}
async function wait(){for(let i=0;i<300;i++){if(!run('busy'))return;await new Promise(r=>setTimeout(r,10));}throw Error('UI operation timed out');}
async function click(id){const e=elements.get(id);assert(!e.disabled,id+' disabled');await e.onclick();await wait();assert.notEqual(elements.get('status').dataset.tone,'error',elements.get('status').textContent);}
async function setAiFeatures(writing,review,comment){
 const mode=writing==='write'?'write':writing==='chat'?'chat':'none';
 for(const role of ['none','chat','write'])elements.get('ai-'+role).checked=role===mode;
 elements.get('ai-review').checked=review;elements.get('ai-comment').checked=comment;
 await elements.get('ai-'+mode).onchange();
}
(async()=>{
 url=await new Promise((resolve,reject)=>{proc.stdout.on('data',chunk=>{const match=String(chunk).match(/http:\/\/127\.0\.0\.1:\d+\/[^\s]+/);if(match)resolve(match[0]);});proc.on('error',reject);proc.on('exit',code=>reject(Error('server exited '+code)));});
 run(html.split('<script>')[1].split('</script>')[0]);await wait();
 assert(elements.get('local-intro').open);await click('close-local-intro');
 assert(elements.get('ai-none').checked);
 assert.strictEqual(run('needsExitConfirmation()'),false);
 for (const field of ['body','chat-input','next-title']) {
   const original=elements.get(field).value;
   elements.get(field).value='尚未保存';
   assert.strictEqual(run('needsExitConfirmation()'),true,field);
   elements.get(field).value=original;
 }
 assert.strictEqual(run('needsExitConfirmation()'),false);
 assert(elements.get('tab-review').hidden && elements.get('tab-chat').hidden && elements.get('open-commentary').hidden);
 await setAiFeatures('write',true,true);
 run('status("上次失败",true)');
 for (const event of ['input','change','click']) {
   docEvents.get(event)?.();
   assert.equal(elements.get('status').dataset.tone,'error',event);
   assert.equal(elements.get('status').textContent,'上次失败',event);
 }
 await run('task("", async () => {})');
 assert.equal(elements.get('status').dataset.tone,'normal');
 run('status("离开前失败",true)');document.hidden=true;docEvents.get('visibilitychange')();
 document.hidden=false;docEvents.get('visibilitychange')();assert.equal(elements.get('work-status').textContent,'离开前失败');
 document.hidden=true;docEvents.get('visibilitychange')();run('status("后台刚完成",true)');
 document.hidden=false;docEvents.get('visibilitychange')();assert.equal(elements.get('status').textContent,'后台刚完成');
 docEvents.get('click')?.();
 assert.equal(elements.get('config').open,false);
 assert.equal(elements.get('step-0')['aria-current'],'step');
 elements.get('tab-chat').click();
 assert(!elements.get('writer-panel').hidden && elements.get('review-panel').hidden);
 elements.get('tab-ledger').click();
 assert(!elements.get('ledger-panel').hidden && elements.get('writer-panel').hidden);
 elements.get('tab-review').click();
 assert.equal(elements.get('status').textContent,'后台刚完成');
 assert.equal(elements.get('new-project-dialog').open,false);
 assert.equal(elements.get('comment').disabled,true);
 assert.equal(elements.get('commentary-reply-area').hidden,true);
 assert.equal(elements.get('auto-review').checked,true);
 assert(html.indexOf('id="rules"')<html.indexOf('id="style"'));
 assert(html.indexOf('id="style"')<html.indexOf('id="review_requirements"'));
 assert.equal(run('state.projects.length'),1);assert(!html.includes('内置演示'));
 elements.get('title').value='初章';elements.get('pacing').value='中段放慢，结尾收住';elements.get('title').oninput();await click('save-card');
 assert(!elements.has('comment-empty-button'));
 const lightStart=routes.length, projectOption=elements.get('project-select').options[0];
 assert(!elements.get('review-ai-style').checked);
 elements.get('review_requirements').value='注意重复解释';
 elements.get('review-ai-style').checked=true;
 await elements.get('review-ai-style').onchange();
 assert(run('state.review_ai_style && reviewSettingsChanged() && !state.review_requirements'));
 assert.equal(elements.get('review_requirements').value,'注意重复解释');
 elements.get('notes').value='台账测试';elements.get('body').value='临时正文';elements.get('tags').value='人物';
 allowConfirm=false;
 assert(!run('canNavigate()'));
 for(const item of ['章节卡（标签）','审稿要求','定稿台账','正文']) assert(confirmations.at(-1).includes(item));
 assert(!confirmations.at(-1).includes('故事规则') && !confirmations.at(-1).includes('临时正文'));
 allowConfirm=true;
 for(const item of ['notes','body','tags']) elements.get(item).value='';
 await click('save-review-requirements');
 assert(run('state.review_ai_style && !reviewSettingsChanged()'));
 elements.get('body').value='保留编辑';
 for(const key of ['rules','style']){
   elements.get(key).value='  局部保存  ';
   await click('save-'+key);
   assert.equal(run('state.'+key),'局部保存');
   assert.equal(elements.get(key).value,'局部保存');
   assert.equal(elements.get('body').value,'保留编辑');
 }
 assert(!routes.slice(lightStart).some(r=>r.route.startsWith('state')));
 assert.strictEqual(elements.get('project-select').options[0],projectOption);
 elements.get('body').value='一段手工正文。';await click('manual');
 const directory=path.join(root,'中文目录 with spaces');elements.get('save-directory').value=directory;await click('apply-directory');
 await click('project-save');assert(fs.existsSync(path.join(directory,'我的小说.novelproj')));
 elements.get('body').value='尚未提交的正文';
 await click('project-rename');assert(elements.get('rename-project-dialog').open);
 elements.get('rename-project-name').value='更名后的小说';await click('confirm-rename');
 assert.equal(run('state.project_name'),'更名后的小说');assert.equal(elements.get('body').value,'尚未提交的正文');
 assert(fs.existsSync(path.join(directory,'更名后的小说.novelproj')));assert(!fs.existsSync(path.join(directory,'我的小说.novelproj')));
 run('autosaveDue.set(project,0); busy=true');await run('autosaveTick()');assert.equal(fs.readdirSync(directory).filter(n=>n.includes('自动保存')).length,0);
 run('busy=false');await run('autosaveTick()');
 const auto=fs.readdirSync(directory).find(n=>n.endsWith('_自动保存.novelproj'));assert(auto);assert.equal(JSON.parse(fs.readFileSync(path.join(directory,auto))).workspace.body,'尚未提交的正文');
 assert.equal(elements.get('body').value,'尚未提交的正文');
 await elements.get('theme-toggle').onclick();assert.equal(document.documentElement.dataset.theme,'night');
 await new Promise(r=>setTimeout(r,30));await elements.get('theme-toggle').onclick();assert.equal(document.documentElement.dataset.theme,'day');
 assert.equal(elements.get('export')['aria-disabled'],'true');
 assert(!elements.get('export').href);
 elements.get('export-scope').value='latest';
 elements.get('export-format').value='rtf';elements.get('export-format').onchange();assert(elements.get('export').href.includes('format=rtf'));
 elements.get('body').value='甲“引文”。尾声。';run('draft.report={logic:"总评内容",issues:[{draft_quote:"引文",source_quote:"引文",source_id:"DRAFT",draft_verified:true,source_verified:true,reason:"问题",suggestion:"修改",severity:"低",kind:"节奏"}]};paintReview()');
 const issue=elements.get('issues').children.find(e=>e.tagName==='article');
 const summary=elements.get('issues').children.find(e=>e.tagName==='details');
 assert(summary.open && summary.children[0].textContent==='审稿总评');
 assert(elements.get('issues').children.indexOf(summary)<elements.get('issues').children.indexOf(issue));
 const [issueHeading, issueFold]=issue.children;
 const issueDetails=issueFold.children[0].children[0];
 const [fold, decision, ignore, adopt]=issueHeading.children;
 const baseline=run('bodyBaseline');
 run('bodyBaseline=$("body").value;paintManuscript()');
 assert.equal(run('issueRanges.length'),1);
 assert.equal(issueDetails.children.filter(e=>e.className==='quote').length,1);
 adopt.onclick();assert(issueFold.inert);assert(run('revisionInstruction()').includes('建议：修改'));
 assert(!decision.hidden);assert.equal(decision.textContent,'已采用');
 fold.onclick();assert(!issueFold.inert && !decision.hidden);
 fold.onclick();assert(issueFold.inert && !decision.hidden);
 fold.onclick();ignore.onclick();assert(issueFold.inert && !decision.hidden);assert.equal(decision.textContent,'已忽略');
 assert(!run('revisionInstruction()').includes('建议：修改'));
 assert.equal(run('issueRanges.length'),0);
 assert.equal(elements.get('body-marks').children.length,0);
 ignore.onclick();assert(decision.hidden);assert.equal(run('issueRanges.length'),1);
 ignore.onclick();adopt.onclick();assert.equal(run('issueRanges.length'),1);
 run('bodyBaseline='+JSON.stringify(baseline));
 fold.onclick();
 run('busy=true');issueDetails.querySelectorAll('button')[0].onclick();assert.equal(elements.get('body').value.slice(elements.get('body').selectionStart,elements.get('body').selectionEnd),'引文');run('busy=false');
 run(`state.deleted_chapters = {98:1}; draft.unavailable_sources=["C98V10"];
      draft.report.skipped_refs=[4,5]; Object.assign(draft.report.issues[0],{source_id:"C98V10",source_quote:"历史摘录"});
      paintReview()`);
 const archivedIssue = elements.get('issues').children.find(e=>e.tagName==='article').children[1].children[0].children[0];
 assert(archivedIssue.children.some(e=>e.textContent.includes("已删除章节（原第 1 章）") && e.textContent.includes("历史摘录")));
 assert(!archivedIssue.querySelectorAll('button').some(e=>e.textContent.includes("定位引用原文")));
 assert(elements.get('issues').children.some(e=>e.textContent.includes("本次未核对第 4、5 章")));
 assert.deepEqual(Array.from(run('quoteRanges("😀甲\\n  乙。", "甲乙。")')[0]),[2,8]);
 assert.equal(run('quoteRanges("只有这里", "没有的引文").length'),0);
 assert.deepEqual(Array.from(run(`quoteRanges('他说：“你好。”','他说:"你好。"')`)[0]),[0,8]);
 elements.get('body').value='重复。中间。重复。';run('locateQuote("重复。")');assert.equal(elements.get('body').selectionStart,0);run('locateQuote("重复。")');assert.equal(elements.get('body').selectionStart,6);
 await click('project-new');assert(elements.get('new-project-dialog').open);
 const newDirectory=path.join(root,'用户选择的目录');
 elements.get('project-name').value='UI 新项目';elements.get('project-directory').value=newDirectory;await click('create-project');
 assert(!elements.get('new-project-dialog').open);assert.equal(run('state.project_name'),'UI 新项目');assert(!elements.get('config').open);
 assert(fs.existsSync(path.join(newDirectory,'UI 新项目.noveldb')));
 elements.get('title').value='新章节';elements.get('title').oninput();await click('save-card');
 await setAiFeatures('none',false,false);
 elements.get('body').value='尚未定稿';run('paintManuscript()');
 assert.equal(elements.get('manual').className,'primary');
 await click('manual');
 assert(elements.get('override-option').hidden && elements.get('ledger-review-hint').hidden);
 assert(!elements.get('version').options[0].textContent.includes('未审'));
 await click('approve');
 const finalId=run('draft.id');
 assert.equal(elements.get('word-count').textContent,'4 汉字');
 assert(elements.get('word-count').title.includes('全书已定稿 4 字符'));
 assert.equal(elements.get('manual').className,'');
 assert(html.indexOf('id="save-notes"')<html.indexOf('id="unapprove"') && html.indexOf('id="unapprove"')<html.indexOf('id="approve"'));
 assert(!elements.get('unapprove').hidden);
 const notesStart=routes.length;
 elements.get('notes').value='单独保存台账';await click('save-notes');
 assert.equal(run('draft.notes'),'单独保存台账');
 assert(!routes.slice(notesStart).some(r=>r.route.startsWith('state')));
 await click('unapprove');
 assert(elements.get('unapprove').hidden && !run('state.can_comment'));
 assert.equal(elements.get('notes').value,'单独保存台账');
 elements.get('notes').value='未定稿台账';await click('save-notes');
 assert(!run('draft.approved'));
 await click('approve');assert.equal(run('draft.id'),finalId);
 elements.get('notes').value='更新后的台账';await click('approve');
 assert.equal(run('draft.id'),finalId);assert.equal(run('state.versions.length'),1);
 assert.equal(run('draft.notes'),'更新后的台账');
 const finalVersion=elements.get('clean-list').children[0].children[0];
 assert(!finalVersion.disabled);finalVersion.checked=true;allowConfirm=false;
 await click('clean-drafts');allowConfirm=true;
 assert(confirmations.at(-1).includes('无法在当前项目恢复') && confirmations.at(-1).includes('包含 1 个已定稿版本'));
 assert(confirmations.at(-1).includes('本章将变为未定稿'));
 assert.equal(run('state.versions.length'),1);
 elements.get('body').value='待清理的定稿';await click('manual');await click('approve');
 elements.get('clean-list').children[0].children[0].checked=true;
 await click('clean-drafts');
 assert.strictEqual(run('state.chapters[0].canon'),null);
 assert(!run('state.can_comment'));
 assert.equal(run('draft.id'),finalId);
 assert(elements.get('version').options[0].textContent.includes('历史定稿'));
 assert.equal(elements.get('notes').value,'更新后的台账');
 await click('approve');
 assert.equal(run('state.can_comment'),true);assert(elements.get('comment').disabled);
 await setAiFeatures('write',true,true);
 assert(!elements.get('override').checked);
 await click('approve');
 assert(!elements.get('override').checked && !run('draft.report'));
 elements.get('override').checked=true;await elements.get('override').onchange();
 assert.equal(run('captureWorkspace().override'),true);
 run('restoreWorkspace(captureWorkspace(),true)');
 assert(elements.get('override').checked);
 elements.get('review-ai-style').checked=true;
 await elements.get('review-ai-style').onchange();
 assert(elements.get('override').checked);
 elements.get('override').checked=false;await elements.get('override').onchange();
 elements.get('review-ai-style').checked=false;
 await elements.get('review-ai-style').onchange();
 modelServer=require('http').createServer((req,res)=>{let data='';req.on('data',part=>data+=part);req.on('end',()=>{
   const request=JSON.parse(data), input=JSON.parse(request.messages[1].content);let answer;
   const testing=input.task==='确认可以回复。';
   assert(!elements.get('model-dots').hidden);
   assert.equal(elements.get('stop-generation').hidden,testing);
   if(testing) answer={body:JSON.stringify({body:'连接正常'})};
   else if(request.model==='writer' && input.question) {
     assert.equal(input.references[0].text,'新版本');
     assert.equal(input.references[0].version,run('draft.id'));
     answer={reply:'聊天里的试写。',summary:'仅为试写'};
   } else if(request.model==='writer') answer={body:input.previous_draft ? '来自创作助手的修订正文。' : '来自创作助手的正文。'};
   else if(request.model==='reviewer'){
     reviewCalls++;
     assert.equal(elements.get('body').value,input.draft,'body must be displayed before any model review request');
     assert.equal(elements.get('body').disabled,false,'body remains readable and selectable');
     assert.equal(elements.get('body').readOnly,true);
     answer={issues:[],logic:'章内逻辑清楚',ai_style:'未发现明显模板化表达',pacing:'场景推进自然',extra:'harmless'};
     if(reviewMode==='fail'||(reviewMode==='retry'&&reviewCalls===1))answer=null;
   } else {
     modelCalls++;
     assert.equal(input.final_chapters.length,1);
     assert.equal(input.final_chapters[0].body,'来自创作助手的修订正文。');
     assert.equal(input.commentator_persona,'一位直率的老编辑');
     if(readerFail){res.statusCode=503;res.end('{}');return;}
     if(input.discussion){assert.equal(input.discussion.at(-1).role,'user');answer={body:'我说得具体一些：可以让这个动作承担信息。'};}
     else {assert.deepEqual(Object.keys(input),['final_chapters','commentator_persona']);answer={body:'读完后，我觉得动作可以再具体一点。'};}
   }
   res.setHeader('Content-Type','application/json');res.end(JSON.stringify({choices:[{finish_reason:'stop',message:{content:answer===null?'请提供正文':(answer.body ?? JSON.stringify(answer))}}]}));
 });});
 await new Promise(resolve=>modelServer.listen(0,'127.0.0.1',resolve));
 const base='http://127.0.0.1:'+modelServer.address().port+'/v1';
 async function configure(role,model){elements.get(role+'-provider').value='custom_endpoint';elements.get(role+'-protocol').value='chat';elements.get(role+'-base').value=base+'/arbitrary?route=chat';elements.get(role+'-model').value=model;await click(role+'-save');}
 await configure('writer','writer');
 await click('writer-test');
 assert(elements.get('model-dots').hidden && elements.get('stop-generation').hidden);
 elements.get('auto-review').checked=false;elements.get('auto-review').onchange();await wait();
 elements.get('refs').value='3，9';await click('save-card');
 await click('generate');
 assert(elements.get('input-preview').open);
 const skippedRefs=elements.get('preview-skipped-refs');
 assert(!skippedRefs.hidden && skippedRefs.textContent.includes('第 3、9 章'));
 assert(!elements.get('preview-confirm').hidden);
 assert.equal(elements.get('body').value,'尚未定稿');
 await click('preview-close');
 elements.get('review_requirements').value='未保存的审稿要求';
 await click('generate');await click('preview-confirm');
 assert.equal(elements.get('review_requirements').value,'未保存的审稿要求');
 elements.get('review_requirements').value=run('reviewBaseline');
 assert.equal(elements.get('body').value,'来自创作助手的正文。');assert.equal(reviewCalls,0);assert.equal(run('draft.report'),null);
 elements.get('refs').value='';await click('save-card');
 await click('write-preview');assert(skippedRefs.hidden);assert.equal(skippedRefs.textContent,'');await click('preview-close');
 await configure('reviewer','reviewer');await click('review');assert.equal(reviewCalls,2);assert(run('draft.report'));
 elements.get('auto-review').checked=true;elements.get('auto-review').onchange();await wait();
 reviewMode='fail';elements.get('instruction').value='改一下';
 await click('revise');assert(elements.get('input-preview').open);
 await elements.get('preview-confirm').onclick();await wait();
 assert.equal(elements.get('status').dataset.tone,'error');assert(elements.get('status').textContent.includes('正文已保存并显示'));
 assert.equal(elements.get('body').value,'来自创作助手的修订正文。');assert.equal(run('draft.report'),null);assert.equal(reviewCalls,4);
 reviewMode='good';await click('review');assert.equal(reviewCalls,5);
 elements.get('review-ai-style').checked=true;
 await elements.get('review-ai-style').onchange();
 assert(html.includes('明确接受审稿问题或按手工定稿导入'));
 assert(elements.get('approval-hint').textContent.includes('可以直接定稿'));
 assert(!elements.get('override').checked);
 await click('approve');
 elements.get('override').checked=true;await elements.get('override').onchange();
 assert(run('draft.approved && !draft.current_review'));
 assert(!run('state.chapters.find(c=>c.number===active).stale'));
 assert.equal(elements.get('review-state').textContent,'旧审稿设置');
 assert(elements.get('override').checked);
 await click('approve');
 assert(elements.get('override').checked);
 assert.equal(reviewCalls,5);
 elements.get('review-ai-style').checked=false;
 await elements.get('review-ai-style').onchange();
 assert(elements.get('override').checked);
 await configure('commentator','reader');assert(!elements.get('comment').disabled);assert.equal(modelCalls,0);
 assert.equal(elements.get('commentator-limit').value,'52000');
 assert(elements.get('comment-budget').textContent.includes('52000'));
 elements.get('commentator-persona').value='🌙\n"甲"';
 elements.get('commentator-persona').oninput();
 assert(elements.get('comment-budget').textContent.includes(String(run('state.comment_sizes[1]')+8)));
 elements.get('commentator-persona').value='一位直率的老编辑';
 await click('comment');assert(elements.get('commentary-body').textContent.includes('读完后'));assert(!elements.get('letter-date').hidden);assert.equal(modelCalls,1);assert.equal(elements.get('commentary-reply-area').hidden,false);
 elements.get('comment-reply').value='请解释你的建议';await click('send-comment-reply');assert.equal(run('state.commentary.messages.length'),2);assert.equal(elements.get('commentary-discussion').children.length,2);assert.equal(elements.get('comment-reply').value,'');
 assert(!elements.get('comment-history-label').hidden);
 elements.get('comment-history').value='0';elements.get('comment-history').onchange();
 assert(elements.get('reply-budget').textContent.includes('略过前 1 轮'));
 readerFail=true;elements.get('comment-reply').value='失败时不要丢掉这条输入';await elements.get('send-comment-reply').onclick();await wait();assert.equal(elements.get('status').dataset.tone,'error');assert.equal(elements.get('comment-reply').value,'失败时不要丢掉这条输入');assert.equal(run('state.commentary.messages.length'),2);readerFail=false;
 const deleteCount=()=>routes.filter(r=>r.route.startsWith('action/delete-comment?')).length;
 const beforeDelete=deleteCount();allowConfirm=false;elements.get('delete-comment').onclick();assert.equal(deleteCount(),beforeDelete);assert(run('state.commentary'));assert(confirmations.at(-1).includes('确定删除'));
 elements.get('comment-menu').open=true;
 allowConfirm=true;await click('delete-comment');assert(!elements.get('comment-menu').open);assert.equal(deleteCount(),beforeDelete+1);assert.equal(run('state.commentary'),null);assert.equal(elements.get('commentary-reply-area').hidden,true);assert.equal(elements.get('comment-reply').value,'');assert.equal(elements.get('commentary-discussion').children.length,0);assert.equal(elements.get('commentator-persona').value,'一位直率的老编辑');assert.equal(elements.get('body').value,'来自创作助手的修订正文。');
 await run('load(active,draft.id)');run('updateButtons()');assert.equal(elements.get('commentary-reply-area').hidden,true);
 await click('comment');
 const callsBefore=modelCalls;
 elements.get('body').value='新版本';await click('manual');assert(!elements.get('comment').disabled);assert(!elements.get('send-comment-reply').disabled);assert(elements.get('commentary-stale-banner').hidden);assert.equal(modelCalls,callsBefore);
 // A full manuscript reference is previewed before sending to the configured writer.
 const versionCount=run('state.versions.length');
 await click('personalize');assert(elements.get('personalize-dialog').open);
 elements.get('chat-style').value='先给结论';await click('save-chat-style');
 await click('personalize');assert.equal(elements.get('chat-style').value,'先给结论');
 elements.get('chat-style').value='未保存';await click('cancel-chat-style');
 await click('chat-version');
 elements.get('chat-input').value='试写一段';
 await click('chat-send');
 assert(elements.get('input-preview').open);
 assert.equal(run('conversation().turns.length'),0);
 assert.notEqual(elements.get('status').textContent,'创作助手正在回复');
 const replyDone=elements.get('preview-confirm').onclick();
 for(const id of ['status','work-status','chat-status']) assert.equal(elements.get(id).textContent,'创作助手正在回复');
 await replyDone;
 for(const id of ['status','work-status','chat-status']) assert.equal(elements.get(id).textContent,'对话已保存');
 assert.equal(run('statusText("服务失败。可以重试。")'),'服务失败。可以重试');
 assert.equal(run('statusText("Connection failed.")'),'Connection failed');
 assert.equal(run('conversation().turns[0].reply'),'聊天里的试写。');
 assert.equal(run('state.versions.length'),versionCount);
 for(const revisionUsesChat of [true,false]){
   elements.get('revision-use-chat').checked=revisionUsesChat;
   elements.get('use-chat').checked=!revisionUsesChat;
   for(const [button,includesChat] of [['revision-preview',revisionUsesChat],['write-preview',!revisionUsesChat]]){
     const before=elements.get('status').textContent;
     await click(button);
     assert.equal(elements.get('status').textContent,before);
     assert.equal(elements.get('work-status').textContent,before);
     assert.equal(elements.get('preview-title').textContent,'当前参考');
     const headings=elements.get('preview-content').children.map(box=>box.children[0].textContent);
     assert.equal(headings.includes('本次改稿底稿'),button==='revision-preview');
     assert.equal(headings.some(text=>text.startsWith('相关聊天')),includesChat);
     assert(elements.get('preview-confirm').hidden);
     await click('preview-close');
   }
 }
 // The textarea normalizes CRLF. Pinned excerpts address original Unicode code points.
 const converted=run(`(() => {
   const original=draft, previous=selectedRanges;
   draft={...draft,body:"甲😀\\r\\n乙丙"};
   selectedRanges=[[1,4],[5,6]];
   const result=selectionReferences().map(ref=>[ref.start,ref.text]);
   selectedRanges=previous;
   draft=original;
   return JSON.stringify(result);
 })()`);
 assert.deepEqual(JSON.parse(converted),[[1,'😀\r\n'],[5,'丙']]);
 const chapterGroups=elements.get('chat-log').children.filter(node=>node.className==='turn-chapter');
 assert.deepEqual(chapterGroups.map(node=>node.textContent),['第 1 章']);
 const citations=elements.get('chat-log').querySelectorAll('button');
 assert.deepEqual(citations.map(button=>button.textContent),['引用','引用']);
 const callsBeforeCiting=modelCalls;
 elements.get('chat-input').value='继续讨论';
 citations[1].click();citations[0].click();citations[1].click();
 assert.deepEqual(Array.from(run('pendingRefs.map(ref=>ref.side)')),['reply','question']);
 assert(run('pendingRefs.every(ref=>ref.kind==="message" && ref.turn===1 && ref.chapter===active)'));
 assert.equal(elements.get('chat-input').value,'继续讨论');
 assert.equal(modelCalls,callsBeforeCiting);
 assert.equal(run('state.versions.length'),versionCount);
 elements.get('chat-menu').open=true;
 await click('chat-clear');
 assert(!elements.get('chat-menu').open);
 assert.equal(run('conversation().turns.length'),0);
 assert.equal(elements.get('body').value,'新版本');
 elements.get('diff-base').value=run('state.versions[1].id');
 await click('compare');
 assert(!elements.get('diff-result').hidden);
 assert(elements.get('diff-result').children.some(node=>node.tagName==='ins'));
 await click('hide-diff');
 assert(elements.get('diff-result').hidden);
 await click('compare');
 assert(!elements.get('diff-result').hidden);
 assert(elements.get('comment-range').hidden);
 for(const n of [2,3,4]){
   await run(`action("card",{number:${n},title:"标题${n}",goal:"",tags:"",refs:""})`);
   const result=await run(`action("manual",{number:${n},body:"章节正文${n}"})`);
   if(n!==3)await run(`action("approve",{number:${n},version:${result.version}})`);
 }
 await run('load(active,draft.id)');run('updateButtons()');
 const end=elements.get('comment-end');
 assert(!elements.get('comment-range').hidden);
 assert.equal(end.value,'2');
 assert.deepEqual(end.options.map(o=>[o.textContent,o.disabled]),[
   ['第1章 新章节',false],['第2章 标题2',false],['第3章 标题3（未定稿）',true],['......',true]]);
 end.value='1';await click('comment');assert.equal(run('state.commentary.end_chapter'),1);
 elements.get('export-format').value='txt';
 elements.get('export-scope').value='final';elements.get('export-scope').onchange();
 const link=elements.get('export');
 let prevented=false;
 allowConfirm=false;link.onclick({preventDefault(){prevented=true;}});
 assert(prevented && confirmations.at(-1).includes('第3章 标题3'));
 assert.equal((await fetch(new URL(link.href,url))).status,400);
 allowConfirm=true;link.onclick({preventDefault(){assert.fail();}});
 const exported=await fetch(new URL(link.href,url));
 assert(exported.ok);
 const book=await exported.text();
 assert(book.includes('章节正文4') && !book.includes('章节正文3') && !book.includes('新版本'));
 elements.get('export-range').value='range';
 elements.get('export-start').value='4';elements.get('export-end').value='4';
 elements.get('export-split').checked=true;elements.get('export-split').onchange();
 assert(elements.get('export-notice').hidden);
 assert(!elements.get('export-bounds').hidden);
 const archive=await fetch(new URL(link.href,url));
 assert(archive.ok);
 assert.equal(archive.headers.get('content-type'),'application/zip');
 elements.get('export-end').value='2';elements.get('export-end').onchange();
 assert.equal(link['aria-disabled'],'true');
 await click('open-book-ledger');
 const search=elements.get('ledger-query');
 search.value='标题2，标题4、标题2 [.*';search.oninput();
 const results=elements.get('ledger-list');
 assert.equal(results.children.length,2);
 assert.deepEqual(results.children.map(row=>row.children[0].children.find(e=>e.tagName==='mark').textContent),['标题2','标题4']);
 search.value='标题4';search.oninput();
 assert.equal(elements.get('ledger-list').children.length,1);
 elements.get('ledger-end').value='2';elements.get('ledger-end').onchange();
 assert.equal(elements.get('ledger-list').children.length,0);
 await click('close-book-ledger');
 const importedSource=path.join(root,'异地项目.novelproj');
 fs.writeFileSync(importedSource,JSON.stringify({format:'novel-workshop-project',version:1,name:'异地项目',rules:'原电脑设定',style:'',chapters:[],drafts:[]}));
 await click('project-link');assert(elements.get('project-settings').open);
 elements.get('import-project-path').value=importedSource;
 await click('project-open');assert(!elements.get('project-settings').open);
 assert.equal(run('state.project_name'),'异地项目');
 assert(fs.existsSync(path.join(root,'异地项目.noveldb')));
 // A failed snapshot must report the committed draft and retry without another version.
 const liveFetch=ctx.fetch;
 ctx.fetch=async(route,config)=> {
   if(route.startsWith('action/save-project?'))throw Error('模拟磁盘写入失败');
   return liveFetch(route,config);
 };
 elements.get('body').value='长文'.repeat(40000);
 await run('queueProjectSave(true)');
 const savedVersion=run('draft.id');
 assert(elements.get('status').textContent.includes('新版本 #'+savedVersion));
 assert(elements.get('save-status').textContent.includes('项目文件保存失败'));
 assert(!elements.get('project-save-error').hidden);
 let posted;
 ctx.fetch=async(route,config)=> {
   if(route.startsWith('action/save-project?'))posted=JSON.parse(config.body);
   return liveFetch(route,config);
 };
 run('pendingRefs=[0,1].map(start=>({kind:"selection",chapter:active,version:draft.id,start,text:draft.body.slice(start,start+70000)}))');
 run('status("已有状态")');
 await run('queueProjectSave(true)');
 assert.equal(elements.get('status').textContent,'已有状态');
 assert(elements.get('project-save-error').hidden);
 assert.equal(run('draft.id'),savedVersion);
 assert.equal(run('state.versions.length'),1);
 assert.equal(posted.workspace.chat_composer.refs[0].length,70000);
 assert(!('text' in posted.workspace.chat_composer.refs[0]));
 assert.equal(run('pendingRefs[0].text.length'),70000);
 const snapshot=JSON.parse(fs.readFileSync(importedSource,'utf8'));
 assert.equal(snapshot.workspace.chat_composer.refs[1].text,run('draft.body.slice(1,70001)'));
 assert.equal(snapshot.drafts.length,1);
 ctx.fetch=liveFetch;
 console.log('PASS: actual UI event script + live HTTP server: initial collapse, field order, new-project dialog, pacing and requirements, generation/revision/review/finalization, directory relocation, direct project save, optional commentator configuration, manual commentary, final-only payload, gating and stale display; body-before-review ordering, auto toggle and manual review, retry/failure preservation, quote selection, persona, reply success/failure and confirmed/cancelled deletion.');
})().catch(e=>{console.error(e);process.exitCode=1;}) .finally(async()=>{for(const id of intervals)clearInterval(id);if(modelServer)modelServer.close();if(proc.exitCode===null && proc.signalCode===null){const stopped=new Promise(done=>proc.once('exit',done));proc.kill();await stopped;}fs.rmSync(root,{recursive:true,force:true,maxRetries:5,retryDelay:100});});
