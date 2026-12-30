const {chromium}=require("playwright-core"), fs=require("fs"), assert=require("node:assert/strict");
(async()=>{
 const browser=await chromium.launch({...(process.env.PDC_BROWSER_PATH ? {executablePath:process.env.PDC_BROWSER_PATH} : {channel:"msedge"}),headless:true});
 try {
 const page=await browser.newPage();
 page.setDefaultTimeout(5000);
 const errors=[];
 page.on("pageerror", e=>{errors.push(e.message); console.log(e.stack)});
 const dir=fs.mkdtempSync(require("node:path").join(require("node:os").tmpdir(),"pdc-"));
 const clip=dir+"/test.webm";
 require("node:child_process").execFileSync(process.env.PDC_FFMPEG||"ffmpeg",["-loglevel","error","-f","lavfi","-i","testsrc2=size=240x134:rate=15","-t","7","-c:v","libvpx","-threads","2","-f","webm",clip]);
 const video=fs.readFileSync(clip); fs.unlinkSync(clip); fs.rmdirSync(dir);
 await page.route("**/*",route=>{
   if(route.request().url().endsWith("/stream")){
     const first=Number((route.request().headers().range||"").match(/(\d+)-/)?.[1]||0);
     return route.fulfill({status:206,contentType:"video/webm",headers:{"accept-ranges":"bytes","content-range":"bytes "+first+"-"+(video.length-1)+"/"+video.length},body:video.subarray(first)});
   }
   return route.fulfill({contentType:"text/html",body:"<html><body><main></main></body></html>"});
 });
 await page.goto("http://mock.test/");
 for(const path of ["node_modules/react/umd/react.production.min.js","node_modules/react-dom/umd/react-dom.production.min.js"])await page.addScriptTag({path:require("node:path").join(require("node:path").dirname(require.resolve(path.includes("react-dom")?"react-dom":"react")),path.split("/").slice(2).join("/"))});
 const installMock=()=>{
 const e=React.createElement;
 const group={parent:{scene_id:1,meta:{title:"Long",duration:20}},members:[{scene_id:2,meta:{title:"Short",duration:10},level:"CUT",confidence:.95,coverage_b:.98}],edges:[{a:1,b:2,level:"CUT",confidence:.95,runs:[{a_start:2,b_start:0,a_end:6,b_end:4}]}]};
 group.members.push({scene_id:3,meta:{title:"Third",duration:12},level:"PART",confidence:.91});
 group.edges.push({a:3,b:1,level:"PART",confidence:.91,runs:[{a_start:1,b_start:3,a_end:4,b_end:6}]});
 window.actions=[];
 let status=location.pathname==="/sample"?{scope:"video",running:true,worker_alive:false,reconfirm:true,phase:"confirming",parked:true,paused:true,confirmed:20,confirm_total:40}:{},ignored=false;
 const client={query:async()=>({data:{findScenes:{scenes:[1,2,3].map(id=>({id,files:Array(window.many===id?2:1).fill().map((_,n)=>({id,path:"/x/"+id+"-"+n+".mp4",width:id===1?1920:1280,height:id===1?1080:720,size:1073741824}))}))}}}),
 mutate:async({variables:{args}})=>{
 window.actions.push(args.action);
 if(location.pathname==="/position"){
   if(args.action==="review"||args.action==="media_list")window.decision=args;
   if(args.action==="clusters"){
     const rest=Array.from({length:26},(_,i)=>({parent:{scene_id:10+i*2},members:[{scene_id:11+i*2}],edges:[{a:10+i*2,b:11+i*2,level:"CUT"}]}));
     group.edges.push({a:2,b:3,level:"CUT"});
     const pair={...group,members:group.members.slice(0,1),edges:group.edges.slice(0,1)};
     return {data:{runPluginOperation:{clusters:window.decision?[...rest,pair]:[group,...rest]}}};
   }
 }
 if(args.action==="media_list"){
   if(args.kind==="block")window.blocked=args.scene_ids;
   if(args.kind==="restore")window.blocked=[];
   return {data:{runPluginOperation:{items:(window.blocked||[]).map(scene_id=>({scene_id,title:"Blocked"}))}}};
 }
 if(args.action==="delete_scenes"){window.removed=args.scene_ids;window.usedTrash=args.trash;return {data:{runPluginOperation:{deleted:args.scene_ids}}};}
 if(args.action==="image_clusters")return {data:{runPluginOperation:{count:1,summary:{},clusters:[{size:7,parent:{image_id:10,meta:{w:9,h:9,files:["/x/10.jpg"]}},members:[11,12,13,14,15,16,17].map(i=>({image_id:i,d:0,meta:{w:5,h:5,files:i===11?["/x/one/a.jpg","/x/two/a.jpg"]:["/x/"+i+".jpg"]}}))}]}}};
 if(args.action==="delete_images"){window.pair=true;return {data:{runPluginOperation:{deleted:[],failed:args.image_ids.map(image_id=>({image_id,error:"x",code:image_id===17?"no_copy":"different"}))}}};}
 if(args.action==="trash"&&window.pair)return {data:{runPluginOperation:{server_time:86401,retention_days:30,token:"t",items:["one","two"].map(key=>({id:11,kind:"image",key,group:"g",parts:2,path:key+".jpg",size:5,at:1,ready:true}))}}};
 if(args.action==="set_config")return {data:{runPluginOperation:args.config}};
 if(args.action==="trash"){
   if(args.kind==="empty")window.emptyToken=args.token;
   if(args.kind==="retention")window.days=args.days;
   return {data:{runPluginOperation:{server_time:86401,retention_days:window.days??30,items:args.kind!=="empty"?[{id:3,kind:"scene",key:"one",path:"example.mp4",size:123,at:1,ready:true}]:[],token:"snapshot"}}};
 }
 if(args.action==="review" && args.kind!=="keep") ignored=args.kind==="ignore";
 if(args.action==="history")return {data:{runPluginOperation:{events:[],ignored:ignored?[[1,2]]:[]}}};
 if(args.action==="preview_merge")return {data:{runPluginOperation:{a:2,b:1,token:"test",changes:[{field:"title",before:"Long",after:"Short"}]}}};
 if(args.action==="merge")window.applied=args.fields;
 if(args.action==="reconfirm")status={scope:"video",running:true,worker_alive:true,reconfirm:true,phase:"confirming",errors:8,confirm_failed:5,confirmed:20,confirm_total:40,preview_revision:20};
 if(args.action==="pause_video")status={...status,paused:args.paused,pause_pending:args.paused,...(window.parks?{parked:true,worker_alive:false}:{})};
 return {data:{runPluginOperation:args.action==="scan_status"?status:args.action==="clusters"?{clusters:ignored?[]:[group]}:{}}};
 }};
 window.PluginApi={React,libraries:{Bootstrap:{Button:"button",Badge:"span",Spinner:"span",Form:{Check:({label,...props})=>e("label",null,e("input",props),label),Control:({as="input",children,...props})=>e(as,props,children)}},Apollo:{gql:x=>x[0],useApolloClient:()=>client},FontAwesomeSolid:{}},components:{Icon:()=>null},patch:{before:()=>{}},register:{route:(_,component)=>ReactDOM.createRoot(document.querySelector("main")).render(e(component))}};
 };
 await page.evaluate(installMock);
 await page.addStyleTag({path:"partialdup.css"});
 await page.addScriptTag({path:"partialdup.js"});
 const click=name=>page.getByRole("button",{name,exact:true}).click();
 await page.locator(".pdc-tile").first().waitFor();
 assert.equal(await page.locator(".pdc-tile").count(),3);
 const language=page.locator(".pdc-language select");
 assert.equal(await language.inputValue(),"en");
 await page.locator(".pdc-tile").nth(1).getByText("Select").click();
 await language.selectOption("fr");
 await page.getByText("Supprimer la sélection (1)").first().waitFor();
 assert.equal(await page.locator(".pdc-page").getAttribute("lang"),"fr");
 assert.equal(await page.evaluate(()=>localStorage.getItem("partial_dup_checker.language")),"fr");
 await click("Vider la sélection");
 await click("Corbeille");
 await page.getByText(/29 jours restants/).waitFor();
 assert.equal(await page.getByLabel("Purge automatique après (jours)").inputValue(),"30");
 await click("Fermer");
 await click("Médias ignorés");await page.getByText("Aucune vidéo ignorée.").waitFor();await click("Fermer");
 await page.locator(".pdc-tile").nth(1).getByText("Supprimer le fichier").click();
 await page.getByText("Mettre à la corbeille (1)").waitFor();await click("Fermer");
 await click("Filtres");await page.getByLabel("Résolution min.").waitFor();await click("Filtres");
 await click("Aide");await page.getByText("Premiers pas").waitFor();await click("Masquer l’aide");
 await click("Images");await page.getByText("Analyser les images").waitFor();await click("Vidéos");
 await language.selectOption("en");
 assert.equal(await page.evaluate(()=>localStorage.getItem("partial_dup_checker.language")),"en");
 assert.equal(await page.locator(".is-keep").count(),1);
 assert.equal(await page.getByRole("button",{name:"Delete selected (0)"}).count(),0);
 assert.equal(await page.locator(".pdc-filters").count(),0);
 assert(await page.locator(".is-keep").getByText("Delete file").isDisabled());
 await page.locator(".pdc-tile").nth(1).getByText("Delete file").click();
 assert.equal(await page.locator(".pdc-removal").count(),1);
 await click("Close");
 await click("Delete 2 duplicates");
 await page.getByLabel("Delete #2").uncheck();
 await click("Move to trash (1)");
 await page.waitForFunction(()=>window.removed);
 assert.deepEqual(await page.evaluate(()=>window.removed),[3]);
 assert(await page.evaluate(()=>window.usedTrash));
 await click("Trash");
 await page.getByText("example.mp4").waitFor();
 await page.getByText(/29 days left/).waitFor();
 await page.getByLabel("Automatic purge after (days)").fill("45");
 await page.locator("dialog").getByRole("button",{name:"Save",exact:true}).click();
 await page.getByText(/44 days left/).waitFor();
 assert.equal(await page.evaluate(()=>window.days),45);
 await click("Empty trash (1)");
 await page.getByText("Trash is empty.").waitFor();
 assert.equal(await page.evaluate(()=>window.emptyToken),"snapshot");
 await click("Close");
 await click("Trash");
 await page.getByLabel("Use temporary trash").uncheck();
 await click("Close");
 await page.locator(".pdc-tile").nth(1).getByText("Delete file").click();
 await page.getByText("Delete permanently (1)").waitFor();
 await click("Close");
 await click("Trash · off");
 await page.getByLabel("Trash off").check();
 await click("Close");
 await page.locator(".pdc-tile").nth(1).getByText("Select").click();
 await click("Delete selected (1)");
 await click("Close");
 await click("Clear");
 assert.equal(await page.getByText("Ignore permanently",{exact:true}).count(),0);
 await page.locator(".pdc-tile").nth(1).getByText("Select").click();
 page.once("dialog",dialog=>dialog.accept());
 await click("Ignore selected");
 await click("Ignored media");
 await page.getByText("Ignored media (1)").waitFor();
 await click("Restore");await page.getByText("No ignored videos.").waitFor();await click("Close");
 await click("Filters");
 await page.getByLabel("Min match %").fill("99");
 await page.getByText("No groups match these filters.").waitFor();
 await click("Reset filters");
 await page.getByLabel("Min minutes").fill("1");
 await page.getByText("No groups match these filters.").waitFor();
 await click("Reset filters");
 await page.getByLabel("Min GiB").fill("3");
 await page.getByText("No groups match these filters.").waitFor();
 await click("Reset filters");
 await page.getByLabel("Min resolution").selectOption("2160");
 await page.getByText("No groups match these filters.").waitFor();
 await click("Reset filters");
 await page.getByLabel("Savings").selectOption("desc");
 await page.getByText("Most pixels").waitFor();
 await page.getByRole("button",{name:"Merge",disabled:false,exact:true}).first().click();
 await page.getByLabel("Title",{exact:true}).check();
 await click("Apply selected (1)");
 await page.locator("dialog").waitFor({state:"detached"});
 assert.deepEqual(await page.evaluate(()=>window.applied),["title"]);
 await click("History"); await page.getByText("Ignored pairs · 0").waitFor(); await click("Close");
 await page.locator(".pdc-pairlist summary").click();
 page.once("dialog", dialog=>dialog.accept());
 await page.getByRole("button",{name:"Ignore pair"}).first().click();
 await page.locator(".pdc-tile").first().waitFor({state:"detached"});
 await click("History"); await click("Restore"); await page.getByText("Ignored pairs · 0").waitFor(); await click("Close");
 await page.locator(".pdc-tile").first().waitFor();
 await page.getByLabel("View",{exact:true}).selectOption("compact");await page.locator(".pdc-layout-compact").waitFor();
 await page.getByLabel("View",{exact:true}).selectOption("list");await page.locator(".pdc-layout-list").waitFor();
 await page.getByLabel("View",{exact:true}).selectOption("grid");
 await page.getByText(/Suggested #1/).waitFor();
 await page.locator(".pdc-video-group").focus();
 await page.keyboard.press("2");
 assert.match(await page.locator(".is-keep").innerText(),/Short/);
 await page.locator(".pdc-tile:not(.is-keep) input").first().check();
 assert.match(await page.locator(".pdc-delbar").innerText(),/1.00 GiB/);
 await page.locator(".pdc-video-group").focus();
 await page.keyboard.press("c");
 await page.getByLabel("Scene 1 passage 1").click();
 await click("Play both");
 await page.waitForFunction(()=>document.querySelectorAll("video")[1].currentTime>.4);
 await click("Pause both");
 const times=await page.locator("video").evaluateAll(els=>els.map(x=>x.currentTime));
 console.log("times",times);
 assert(Math.abs(times[0]-times[1]-2)<.25);
 await click("Compare three");
 await click("Play all");
 await page.waitForFunction(()=>document.querySelectorAll("video")[2].currentTime>1.3);
 await click("Pause all");
 const ts=await page.locator("video").evaluateAll(els=>els.map(x=>x.currentTime));
 console.log("triple",ts);
 assert.equal(ts.length,3);
 assert(Math.abs(ts[0]-ts[1]-2)<.25 && Math.abs(ts[0]-ts[2]-2)<.25);
 await click("Close"); await click("Confirm only"); await click("Pause");
 await page.getByText(/Paused · Deep confirmation 20\/40/).waitFor();
 assert.equal(await page.locator("details.pdc-issues[open]").count(),0);
 assert.match(await page.locator("details.pdc-issues summary").innerText(),/8 skipped scenes · 5 unverified pairs/);
 await click("Resume");
 await page.getByRole("button",{name:/Preview .*1 groups/}).click();
 assert.equal(await page.locator(".pdc-tile input:enabled").count(),0);
 await page.setViewportSize({width:390,height:844});
 assert(await page.locator(".pdc-grid").evaluate(el=>el.scrollWidth<=el.clientWidth));
 // A saved checkpoint permits review, but the sample must never invoke deletion.
 await page.goto("http://mock.test/sample");
 for(const name of ["react","react-dom"])await page.addScriptTag({path:require("node:path").join(require("node:path").dirname(require.resolve(name)),"umd",name+".production.min.js")});
 await page.evaluate(installMock);
 await page.addStyleTag({path:"partialdup.css"});
 await page.addScriptTag({content:fs.readFileSync("partialdup.js","utf8").replace('PLUGIN_ID = "partial_dup_checker"','PLUGIN_ID = "pdc_preview_016"')});
 const resume=page.getByRole("button",{name:"Resume confirmation"});
 await resume.waitFor();
 assert(await resume.isEnabled());
 await page.locator(".pdc-tile:not(.is-keep) input").first().check();
 assert(await resume.isDisabled());
 assert.equal(await page.getByText(/from disk/).count(),0);
 await click("Preview removal");
 await click("Simulate 1 removal");
 assert.equal(await page.locator(".pdc-tile").count(),2);
 await click("Undo simulation (1)");
 assert.equal(await page.locator(".pdc-tile").count(),3);
 assert(await resume.isEnabled());
 assert(!(await page.evaluate(()=>window.actions.some(a=>["delete_scenes","reconfirm","scan"].includes(a)))));
 assert.deepEqual(errors,[]);
 {
   await language.selectOption("fr");
   await page.goto("http://mock.test/position");
   for(const name of ["react","react-dom"])await page.addScriptTag({path:require("node:path").join(require("node:path").dirname(require.resolve(name)),"umd",name+".production.min.js")});
   await page.evaluate(installMock);
   await page.addStyleTag({path:"partialdup.css"});
   await page.addScriptTag({path:"partialdup.js"});
   assert.equal(await language.inputValue(),"fr");
   await click("Réglages");
   await page.getByText("Réglages du plugin").waitFor();
   const access=page.locator('.pdc-settings select:has(option[value="transfer"])');
   await access.waitFor();
   assert.equal(await access.inputValue(),"shared");
   await access.selectOption("transfer");
   assert.equal(await access.inputValue(),"transfer");
   await access.selectOption("shared");
   await page.locator(".pdc-settings").getByText("Fermer").click();
   await language.selectOption("en");
   const first=page.locator(".pdc-video-group").first();
   page.once("dialog",d=>d.accept());
   await first.locator(".pdc-tile").nth(2).getByText("Ignore in this group",{exact:true}).click();
   await first.locator(".pdc-tile").nth(2).waitFor({state:"detached"});
   const decision=await page.evaluate(()=>window.decision);
   assert.deepEqual(decision,{action:"review",kind:"ignore_in_group",a:3,peers:[1,2]});
   assert.deepEqual(await first.locator("small").allTextContents(),["#1","#2"]);
 }
 // Without a choice made here, the language is that of the Stash interface. A choice stays.
 for(const [saved,stash,want] of [[null,"fr-FR","Supprimer le fichier"],[null,"en-GB","Delete file"],["en","fr-FR","Delete file"]]){
   await page.goto("http://mock.test/");
   for(const name of ["react/umd/react.production.min.js","react-dom/umd/react-dom.production.min.js"])await page.addScriptTag({path:require("node:path").join(require("node:path").dirname(require.resolve(name.split("/")[0])),name.split("/").slice(1).join("/"))});
   await page.evaluate(installMock);
   await page.evaluate(([saved,stash])=>{
     localStorage.clear(); if(saved)localStorage.setItem("partial_dup_checker.language",saved);
     window.fetch=async()=>({json:async()=>({data:{configuration:{plugins:{},interface:{language:stash}}}})});
   },[saved,stash]);
   await page.addScriptTag({path:"partialdup.js"});
   const button=page.locator(".pdc-tile").nth(1).locator(".pdc-danger").getByText(want);
   await button.waitFor();
   assert.equal(await page.locator(".pdc-vhead").getByText(want).count(),0);       // never beside Merge
 }
 // While a scan runs the review is locked, and says why. A pause frees every action.
 await page.goto("http://mock.test/");
 for(const name of ["react","react-dom"])await page.addScriptTag({path:require("node:path").join(require("node:path").dirname(require.resolve(name)),"umd",name+".production.min.js")});
 await page.evaluate(installMock);
 await page.evaluate(()=>{window.parks=true;window.many=3;localStorage.setItem("partial_dup_checker.language","en")});
 await page.addScriptTag({path:"partialdup.js"});
 const actions=["Keep","Merge","Ignore in this group","Delete file"], tile=page.locator(".pdc-tile:not(.is-keep)").first();
 await tile.waitFor(); await click("Confirm only");
 await page.getByText("Pause the scan to delete, merge or ignore videos.").waitFor();
 assert(await tile.getByRole("button",{name:"Delete file"}).isDisabled());
 await click("Pause"); await page.getByText("Checkpoint saved").waitFor();
 assert.equal(await page.locator(".pdc-locked").count(),0);
 for(const name of actions)assert(await tile.getByRole("button",{name,exact:true}).isEnabled(),name);
 // A scene with two files goes whole: both are listed before the click.
 await page.getByRole("button",{name:"Delete file"}).last().click();
 await page.getByText("2 identical files, all removed:").waitFor();
 assert.match(await page.locator(".pdc-files").innerText(),/3-0\.mp4\s+\/x\/3-1\.mp4/);
 await click("Close");
 await tile.locator("input[type=checkbox]").check();
 for(const name of [/^Delete selected/,/^Ignore selected/])assert(await page.getByRole("button",{name}).first().isEnabled(),String(name));
 // Images: the files are listed, refusals share one sentence, a media is one line in the trash.
 await page.locator(".pdc-language select").selectOption("fr");
 await click("Images");
 await page.locator(".pdc-img-item").first().waitFor();
 await click("Supprimer 7 doublons");
 await page.getByText("1 image a plusieurs fichiers. Ils partent tous : 8 fichiers au total.").waitFor();
 assert.match(await page.locator(".pdc-files").innerText(),/two\/a\.jpg/);
 await click("Mettre à la corbeille (7)");
 const said=await page.locator(".pdc-error").innerText();
 assert.match(said,/6 images non supprimées : leurs fichiers ne sont pas identiques/);
 assert.match(said,/1 image \(#17\) non supprimée : aucune copie/);
 await click("Corbeille");
 await page.getByRole("button",{name:"Restaurer les 2 fichiers"}).waitFor();
 assert.equal(await page.getByRole("button",{name:/^Restaurer le/}).count(),1);
 assert.deepEqual(errors,[]);
 console.log("UI OK");
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
