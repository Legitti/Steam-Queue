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
function readSteam(sid, page, id, seq) {
  const pattern=id ? "/gamecards/"+id : "/badges";
  if(location.origin!=="https://steamcommunity.com" ||
     !location.pathname.replace(/\/$/,"").endsWith(pattern)) return {type:"unexpected"};
  let viewer=String(window.g_steamID||"");
  if(!viewer && /^[1-9]\d{0,9}$/.test(String(window.g_AccountID)))
    viewer=String(76561197960265728n+BigInt(window.g_AccountID));
  if(!viewer) return {type:"login"};
  if(viewer!==sid) return {type:"wrong"};
  try {
    if(id) return {type:"count",id,seq,count:countDrops(document.querySelector(".progress_info_bold"))};
    const result=parseBadges(document,page);
    return {type:"badges",page,pages:result.pages,checked:result.checked,games:result.games};
  } catch(e) {
    return {type:"error",message:"Unreadable Steam drop counts. Check the account and try again."};
  }
}
