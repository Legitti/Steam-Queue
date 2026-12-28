"use strict";
function countDrops(element) {
  const text = element?.textContent.replace(/\s+/g," ").trim() || "";
  const hit = text.match(/^(no|\d+) (?:more )?card drops? remaining[.!]?$/i);
  if (!hit) throw Error("Steam did not show a readable remaining drop count.");
  return /^no$/i.test(hit[1]) ? 0 : Number(hit[1]);
}
function parseBadges(doc, page) {
  const here=doc.querySelector(".page_current");
  if ((here && Number(here.textContent.trim())!==page) || (!here && page>1))
    throw Error("Unexpected badge page. Fetch again.");
  const links=[...doc.querySelectorAll("a.pagelink")].map(a=>Number(a.textContent.trim())).filter(Number.isInteger);
  const pages=Math.max(page,...links);
  const games=[];
  let checked=0;
  for (const row of doc.querySelectorAll(".badge_row")) {
    const link=row.querySelector("a.badge_row_overlay")?.getAttribute("href") || "";
    const id=link.match(/\/gamecards\/(\d+)/)?.[1] ||
      row.querySelector(".card_drop_info_dialog[id]")?.id.match(/card_drop_info_dialog_(\d+)/)?.[1];
    if (!id || /border=1/.test(link) || /_1$/.test(row.id)) continue;
    const info=row.querySelector(".badge_title_stats_content .progress_info_bold");
    if (!info) continue;
    const count=countDrops(info);
    checked++;
    if (count) {
      const title=row.querySelector(".badge_title")?.cloneNode(true);
      title?.querySelectorAll(".badge_view_details,.badge_title_stats").forEach(e=>e.remove());
      games.push([id,title?.textContent.replace(/\s+/g," ").trim().slice(0,200)||"App "+id,count]);
    }
  }
  if (!doc.querySelector(".badge_row")) throw Error("Badges unavailable. Check your Steam Community sign-in.");
  return {pages,games,checked};
}
async function companion() {
  const match=location.hash.match(/^#sq=(\d{4,5})-([a-f0-9]{48})-(\d{17})$/);
  if (!match) return;
  const [,port,token,sid]=match;
  history.replaceState(null,"",location.pathname+location.search);
  const send=data=>chrome.runtime.sendMessage({port:Number(port),token,data});
  const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const box=document.createElement("div");
  box.style.cssText="position:fixed;bottom:18px;left:18px;padding:14px 18px;background:#080808;color:#f9b420;border:1px solid #f9b420;border-radius:12px;max-width:390px;font:15px sans-serif;z-index:2147483647";
  document.body.append(box);
  const status=t=>box.textContent="Steam Queue • "+t;
  async function read(path) {
    const response=await fetch("/profiles/"+sid+"/"+path,{credentials:"same-origin",cache:"no-store",signal:AbortSignal.timeout(35000)});
    if (!response.ok) throw Error("Steam HTTP "+response.status+". Wait and fetch again.");
    const url=new URL(response.url);
    if (url.origin!==location.origin || !url.pathname.endsWith("/"+path.split("?")[0].replace(/\/$/,"")) &&
        !url.pathname.endsWith("/"+path.split("?")[0]))
      throw Error("Steam redirected the request. Check your sign-in.");
    const html=await response.text();
    const account=html.match(/\bg_steamID\s*=\s*["'](\d{17})["']/)?.[1];
    if (account!==sid) throw Error("Sign into Steam Community with the Steam ID in Settings, then fetch again.");
    return new DOMParser().parseFromString(html,"text/html");
  }
  try {
    let cmd=await send({type:"hello"});
    if (!cmd || cmd.action!=="scan") throw Error("Could not pair with Steam Queue. Try Fetch cards again.");
    let pages=1, checked=0;
    const found=new Map();
    for(let page=1;page<=pages;page++) {
      if(page>1) await pause(1600);
      status("Checking badge page "+page+" of "+pages+"… Keep this tab open.");
      const data=parseBadges(await read("badges/?l=english&p="+page),page);
      pages=Math.max(pages,data.pages);
      checked+=data.checked;
      data.games.forEach(g=>found.set(g[0],g));
      if(!await send({type:"page",page,pages})) throw Error("Scan cancelled.");
    }
    if (!checked) throw Error("Steam did not provide private drop counts. Check the signed-in account.");
    cmd=await send({type:"list",games:[...found.values()]});
    while(cmd && cmd.action!=="end") {
      if (cmd.action==="check" && /^\d+$/.test(cmd.id)) {
        const doc=await read("gamecards/"+cmd.id+"/?l=english");
        const count=countDrops(doc.querySelector(".progress_info_bold"));
        status("App "+cmd.id+" • "+count+(count===1?" drop":" drops")+" left. Keep this tab open.");
        cmd=await send({type:"count",id:cmd.id,seq:cmd.seq,count});
      } else {
        status("Connected. Keep this tab open while using Cards.");
        await pause(8000);
        cmd=await send({type:"ping"});
      }
    }
    status("Disconnected. You can close this tab.");
  } catch(e) {
    status(e.message);
    await send({type:"error",message:e.message}).catch(()=>{});
  }
}
companion();
