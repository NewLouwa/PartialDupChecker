const {chromium}=require("playwright-core"), fs=require("fs"), assert=require("node:assert/strict");
(async()=>{
 const browser=await chromium.launch({channel:"msedge",headless:true});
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
 await page.evaluate(()=>{
 const e=React.createElement;
 const group={parent:{scene_id:1,meta:{title:"Long",duration:20}},members:[{scene_id:2,meta:{title:"Short",duration:10},level:"CUT",confidence:.95,coverage_b:.98}],edges:[{a:1,b:2,level:"CUT",confidence:.95,runs:[{a_start:2,b_start:0,a_end:6,b_end:4}]}]};
 let status={},ignored=false;
 const client={query:async()=>({data:{findScenes:{scenes:[1,2].map(id=>({id,files:[{id,width:id===1?1920:1280,height:id===1?1080:720,size:1073741824}]}))}}}),
 mutate:async({variables:{args}})=>{
 if(args.action==="review" && args.kind!=="keep") ignored=args.kind==="ignore";
 if(args.action==="history")return {data:{runPluginOperation:{events:[],ignored:ignored?[[1,2]]:[]}}};
 if(args.action==="preview_merge")return {data:{runPluginOperation:{a:2,b:1,token:"test",changes:[{field:"title",before:"Long",after:"Short"}]}}};
 if(args.action==="merge")window.applied=args.fields;
 if(args.action==="reconfirm")status={scope:"video",running:true,worker_alive:true,reconfirm:true,phase:"confirming",errors:8,confirm_failed:5,confirmed:20,confirm_total:40,preview_revision:20};
 if(args.action==="pause_video")status={...status,paused:args.paused,pause_pending:args.paused};
 return {data:{runPluginOperation:args.action==="scan_status"?status:args.action==="clusters"?{clusters:ignored?[]:[group]}:{}}};
 }};
 window.PluginApi={React,libraries:{Bootstrap:{Button:"button",Badge:"span",Spinner:"span",Form:{Check:({label,...props})=>e("label",null,e("input",props),label),Control:"input"}},Apollo:{gql:x=>x[0],useApolloClient:()=>client},FontAwesomeSolid:{}},components:{Icon:()=>null},patch:{before:()=>{}},register:{route:(_,component)=>ReactDOM.createRoot(document.querySelector("main")).render(e(component))}};
 });
 await page.addStyleTag({path:"partialdup.css"});
 await page.addScriptTag({path:"partialdup.js"});
 const click=name=>page.getByRole("button",{name,exact:true}).click();
 await page.locator(".pdc-tile").first().waitFor();
 assert.equal(await page.locator(".pdc-tile").count(),2);
 assert.equal(await page.locator(".is-keep").count(),1);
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
 await page.getByRole("button",{name:"Merge",disabled:false,exact:true}).click();
 await page.getByLabel("Title",{exact:true}).check();
 await click("Apply selected (1)");
 await page.locator("dialog").waitFor({state:"detached"});
 assert.deepEqual(await page.evaluate(()=>window.applied),["title"]);
 await click("History"); await page.getByText("Ignored pairs · 0").waitFor(); await click("Close");
 await page.locator(".pdc-pairlist summary").click();
 page.once("dialog", dialog=>dialog.accept());
 await click("Ignore pair");
 await page.locator(".pdc-tile").first().waitFor({state:"detached"});
 await click("History"); await click("Restore"); await page.getByText("Ignored pairs · 0").waitFor(); await click("Close");
 await page.locator(".pdc-tile").first().waitFor();
 await click("Keep");
 assert.match(await page.locator(".is-keep").innerText(),/Short/);
 await page.locator(".pdc-tile:not(.is-keep) input").check();
 assert.match(await page.locator(".pdc-delbar").innerText(),/1.00 GiB/);
 await click("Compare"); await click("Play both");
 await page.waitForFunction(()=>document.querySelectorAll("video")[1].currentTime>.4);
 await click("Pause both");
 const times=await page.locator("video").evaluateAll(els=>els.map(x=>x.currentTime));
 console.log("times",times);
 assert(Math.abs(times[0]-times[1]-2)<.25);
 await click("Close"); await click("Confirm only"); await click("Pause");
 await page.getByText(/Paused · Deep confirmation 20\/40/).waitFor();
 assert.equal(await page.locator("details.pdc-issues[open]").count(),0);
 assert.match(await page.locator("details.pdc-issues summary").innerText(),/8 skipped scenes · 5 unverified pairs/);
 await click("Resume");
 await page.getByRole("button",{name:/Preview .*1 groups/}).click();
 assert.equal(await page.locator(".pdc-tile input:enabled").count(),0);
 await page.setViewportSize({width:390,height:844});
 assert(await page.locator(".pdc-grid").evaluate(el=>el.scrollWidth<=el.clientWidth));
 assert.deepEqual(errors,[]);
 console.log("UI OK");
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
