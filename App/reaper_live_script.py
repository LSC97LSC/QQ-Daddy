"""Embedded plain Lua for the opt-in REAPER action, shared by full/Lite and both platforms."""

LUA = r'''-- QQ Daddy | REAPER 7 Live. Run explicitly in the DAW. No network or startup changes.
local R = reaper
local ns = "com.qingaudio.qqdaddy.reaper"
local root = debug.getinfo(1, "S").source:sub(2):match("^(.*[/\\])")
local function guid() return (R.genGuid(""):gsub("[^%x]", ""):lower()) end
local id = guid()
if not root or #id ~= 32 or R.GetExtState(ns, "owner") ~= "" then return end
local source=debug.getinfo(1,"S").source:sub(2)
local action=source:sub(#root+1)
local ready, inbox = root..id..".live", root..id..".in"
local function check(test, err) if not test then error(err, 0) end end
local function finite(x) return type(x) == "number" and x == x and math.abs(x) < math.huge end
local function quote(s)
  return '"'..s:gsub('[%c\\"]', function(c) return string.format("\\u%04x", c:byte()) end)..'"'
end
local function json(x)
  if type(x) == "string" then return quote(x) end
  if type(x) == "boolean" then return tostring(x) end
  if finite(x) then return string.format("%.17g", x):gsub(",", ".") end
  if type(x) ~= "table" then return "null" end
  local out = {}
  if x[1] or not next(x) then
    for i,v in ipairs(x) do out[i]=json(v) end
    return "["..table.concat(out,",").."]"
  end
  for k,v in pairs(x) do out[#out+1]=quote(k)..":"..json(v) end
  return "{"..table.concat(out,",").."}"
end
local function publish(path, data)
  local f = io.open(path..".tmp","wb")
  if not f then return false end
  local ok = f:write(data)
  if not f:close() or not ok then os.remove(path..".tmp") return false end
  return os.rename(path..".tmp", path)
end
local function same(a,b) return finite(a) and finite(b) and math.abs(a-b)<=1e-7 end
local project, filename, master, projectID, history
local owner, tickets, last, quit = nil, {}, R.time_precise(), false
local function current()
  local p, name = R.EnumProjects(-1, "")
  check(p, "no_active_project")
  local m = R.GetTrackGUID(R.GetMasterTrack(p))
  if p~=project or name~=filename or master~=m then
    project,filename,master,projectID,history=p,name,m,guid(),nil
    tickets={}
  end
  return {project=projectID, name=name:match("[^/\\]+$") or "", unsaved_path=name=="",
          dirty=R.IsProjectDirty(p)~=0, revision=R.GetProjectStateChangeCount(p),
          tracks=R.CountTracks(p), play_state=R.GetPlayStateEx(p), version=R.GetAppVersion()}
end
local function trackAt(i)
  local t=R.GetTrack(project,i)
  check(t,"track_missing")
  return t
end
local function locate(key)
  local t
  for i=0,R.CountTracks(project)-1 do
    local v=trackAt(i)
    if R.GetTrackGUID(v)==key then check(not t,"duplicate_track_guid") t=v end
  end
  check(t,"track_missing")
  return t
end
local function fxAt(t, key)
  local found
  for i=0,R.TrackFX_GetCount(t)-1 do
    if R.TrackFX_GetFXGUID(t,i)==key then check(not found,"duplicate_fx_guid") found=i end
  end
  check(found,"fx_missing")
  return found
end
local function trackName(t)
  local _, s=R.GetTrackName(t,"")
  return s
end
local function fxName(t,i)
  local ok,s=R.TrackFX_GetFXName(t,i,"")
  check(ok,"fx_name_unavailable")
  return s
end
local function fxRow(t,i)
  return {index=i,fx=R.TrackFX_GetFXGUID(t,i),name=fxName(t,i),
          enabled=R.TrackFX_GetEnabled(t,i),offline=R.TrackFX_GetOffline(t,i),
          parameters=R.TrackFX_GetNumParams(t,i)}
end
local function paramRow(t,i,n)
  local ok,name=R.TrackFX_GetParamName(t,i,n,"")
  local _,display=R.TrackFX_GetFormattedParamValue(t,i,n,"")
  local _,ident=R.TrackFX_GetParamIdent(t,i,n,"")
  return {index=n,name=ok and name or "",ident=ident,display=display,
          value=R.TrackFX_GetParamNormalized(t,i,n)}
end
local function available(i)
  local ok,title,ident=R.EnumInstalledFX(i)
  if ok then return {index=i,name=title,ident=ident} end
end
local function trustedFormat(title)
  return title:match("^VST3?: ") or title:match("^AU: ") or title:match("^CLAP: ") or title:match("^JS: ")
end
local mixer={volume="D_VOL",pan="D_PAN",mute="B_MUTE",solo="I_SOLO"}
local function readView(a,info)
  local view=a.view
  local offset=tonumber(a.offset or "0")
  check(offset and offset%1==0 and offset>=0 and offset<=99999,"bad_offset")
  -- Only the most recent page can authorize edits. Status probes never replace it.
  tickets={}
  local function ticket(row,t,i)
    local key=guid()
    tickets[key]={info=info,row=row,kind=view,at=R.time_precise(),
                  track=t and R.GetTrackGUID(t),track_name=t and trackName(t),
                  fx=i and R.TrackFX_GetFXGUID(t,i),fx_name=i and fxName(t,i)}
    row.target=key
  end
  local result={info=info,view=view,rows={},offset=offset}
  local t,i,limit
  if view=="transport" then
    local row={play_state=info.play_state}
    result.rows[1]=row
    ticket(row)
    return result
  elseif view=="tracks" then limit=info.tracks
  else
    t=locate(a.track)
    result.track=a.track
    result.track_name=trackName(t)
    if view=="fx" then limit=R.TrackFX_GetCount(t)
    elseif view=="parameters" then
      i=fxAt(t,a.fx)
      result.slot=fxRow(t,i)
      check(not result.slot.offline,"fx_offline")
      limit=result.slot.parameters
    else check(view=="catalog","bad_view") end
  end
  local scanned=0
  local filter=(a.filter or ""):lower()
  for n=offset,math.min((limit or 100000)-1,offset+511) do
    local row
    if view=="tracks" then
      t=trackAt(n)
      row={index=n,track=R.GetTrackGUID(t),name=trackName(t),automation=R.GetTrackAutomationMode(t),
           pan_mode=R.GetMediaTrackInfo_Value(t,"I_PANMODE"),fx_count=R.TrackFX_GetCount(t)}
      for k,v in pairs(mixer) do row[k]=R.GetMediaTrackInfo_Value(t,v) end
      if row.volume>0 then row.db=20*math.log(row.volume,10) end
      ticket(row,t)
    elseif view=="fx" then row=fxRow(t,n)
    elseif view=="parameters" then
      row=paramRow(t,i,n)
      if row.name~="" and finite(row.value) then ticket(row,t,i) end
    else
      row=available(n)
      if not row then limit=n break end
      if not (row.name:lower():find(filter,1,true) and trustedFormat(row.name)) then row=nil
      else ticket(row,t) end
    end
    scanned=scanned+1
    if row then
      result.rows[#result.rows+1]=row
      if #result.rows==32 then break end
    end
  end
  if not limit or offset+scanned<limit then result.next_offset=offset+scanned end
  return result
end
local function stopped() check(R.GetPlayStateEx(project)==0,"stop_playback_first") end
local function allowWrite(t)
  check((R.GetPlayStateEx(project)&4)==0,"recording")
  local mode=R.GetGlobalAutomationOverride()
  check(mode<=1,"global_automation_override")
  if t then check(R.GetTrackAutomationMode(t)<=1,"automation_write") end
end
local function bind(a,info)
  local b=tickets[a.target]
  tickets={}
  check(b and R.time_precise()-b.at<=90,"expired_or_unknown_target")
  check(b.info.project==info.project and b.info.revision==info.revision,"project_changed")
  local t=b.track and locate(b.track)
  check(not t or b.track_name==trackName(t),"track_changed")
  allowWrite(t)
  return b,t,b.row
end
-- Inspect only the bound control, never an arbitrary host action or file.
local function previous(b,label)
  local t=locate(b.track)
  if trackName(t)~=b.track_name then return false end
  if b.kind=="tracks" then
    return same(R.GetMediaTrackInfo_Value(t,mixer[label]),b.row[label])
  elseif b.kind=="parameters" then
    local i=fxAt(t,b.fx)
    local r=paramRow(t,i,b.row.index)
    return r.name==b.row.name and r.ident==b.row.ident and same(r.value,b.row.value)
  end
  if R.TrackFX_GetCount(t)~=#b.old_fx then return false end
  for n,key in ipairs(b.old_fx) do
    if R.TrackFX_GetFXGUID(t,n-1)~=key then return false end
  end
  return true
end
-- An unrelated deferred action can change a track without an undo point or a
-- revision bump. Never rewind the whole project. Invert only our verified edit.
local function inverse(h)
  local b,label,post=h.binding,h.label,h.post
  local t=locate(b.track)
  allowWrite(t)
  check(trackName(t)==b.track_name,"track_changed")
  if b.kind=="tracks" then
    local k=mixer[label]
    check(same(R.GetMediaTrackInfo_Value(t,k),post.value),"undo_value_changed")
    return function() return R.SetMediaTrackInfo_Value(t,k,b.row[label]) end
  elseif b.kind=="parameters" then
    local i=fxAt(t,b.fx)
    local n=b.row.index
    check(not R.TrackFX_GetOffline(t,i) and fxName(t,i)==b.fx_name and
          not R.GetFXEnvelope(t,i,n,false),"undo_fx_changed")
    local r=paramRow(t,i,n)
    check(r.name==b.row.name and r.ident==b.row.ident and same(r.value,post.value),"undo_parameter_changed")
    return function()
      local ok=R.TrackFX_SetParamNormalized(t,i,n,b.row.value)
      R.TrackFX_EndParamEdit(t,i,n)
      return ok
    end
  end
  local i=fxAt(t,post.fx)
  check(i==#b.old_fx and R.TrackFX_GetCount(t)==i+1,"undo_chain_changed")
  for n,k in ipairs(b.old_fx) do check(R.TrackFX_GetFXGUID(t,n-1)==k,"undo_chain_changed") end
  local now=fxRow(t,i)
  check(now.enabled==post.enabled and not now.offline and now.parameters==post.parameters
        and now.name==post.name,"undo_insert_changed")
  for n=0,now.parameters-1 do
    check(same(R.TrackFX_GetParamNormalized(t,i,n),b.controls[n])
          and not R.GetFXEnvelope(t,i,n,false),"undo_insert_changed")
  end
  return function() return R.TrackFX_Delete(t,i) end
end
local function restore(h)
  local fn=inverse(h)
  local p=project
  R.Undo_OnStateChangeEx2(p,"Before QQ Daddy restore",-1,-1)
  R.Undo_BeginBlock2(p)
  local ok,wrote=pcall(fn)
  R.Undo_EndBlock2(p,"QQ Daddy restore "..h.label,-1)
  local after=current()
  local checked,restored=pcall(previous,h.binding,h.label)
  if not (ok and wrote and checked and restored and after.project==h.info.project and
          after.tracks==h.info.tracks) then
    return {verified=false,error="undo_unverified",info=after}
  end
  return {verified=true,info=after,scope="only_our_last_change"}
end
local function commit(b,label,fn)
  local key=guid()
  local p=project
  local title="QQ Daddy "..label.." ["..key:sub(1,12).."]"
  history=nil
  -- Other deferred scripts may have created tracks without committing an undo point.
  R.Undo_OnStateChangeEx2(p,"Before QQ Daddy "..label,-1,-1)
  R.Undo_BeginBlock2(p)
  local ok,res=pcall(fn)
  R.Undo_EndBlock2(p,title,-1)
  local info=current()
  local result={info=info,verified=ok,readback=ok and res or nil}
  if ok and p==project and R.Undo_CanUndo2(p)==title and (b.kind~="catalog" or b.controls) then
    history={key=key,title=title,info=info,post=res,binding=b,label=label,entry=R.Undo_GetCurEntry and R.Undo_GetCurEntry(p)}
    result.undo=key
  end
  if not ok or p~=project then
    result.verified=false
    result.error="write_unverified"
    result.detail=tostring(res):sub(1,200)
  end
  return result
end
local function apply(a,info)
  local b,t,row=bind(a,info)
  local value,expected,field=tonumber(a.value),tonumber(a.expected),a.field
  if a.op=="add_fx" then
    stopped()
    check(b.kind=="catalog" and a.name==row.name and trustedFormat(row.name),"wrong_fx_target")
    local item=available(row.index)
    check(item and item.name==row.name and item.ident==row.ident,"catalog_changed")
    local matches=0
    for n=0,99999 do
      local other=available(n)
      if not other then break end
      if other.name==row.name then matches=matches+1 end
      check(n~=99999,"catalog_limit")
    end
    check(matches==1,"ambiguous_fx")
    local count=R.TrackFX_GetCount(t)
    b.old_fx={}
    for n=0,count-1 do b.old_fx[n+1]=R.TrackFX_GetFXGUID(t,n) end
    return commit(b,"FX",function()
      local ix=R.TrackFX_AddByName(t,row.name,false,-1)
      check(ix==count and R.TrackFX_GetCount(t)==count+1,"insert_rejected")
      local out=fxRow(t,ix)
      local known,ident=R.TrackFX_GetNamedConfigParm(t,ix,"fx_ident")
      check(out.name==row.name and not out.offline and out.fx and
            known and ident~="" and (ident==row.ident or
             (row.name:match("^VST3?: ") and ident:gsub("<%-?%d+$","")==row.ident)),"insert_identity_unverified")
      if out.parameters<=1024 then
        b.controls={}
        for n=0,out.parameters-1 do b.controls[n]=R.TrackFX_GetParamNormalized(t,ix,n) end
      end
      out.ident=ident
      return out
    end)
  end
  check(finite(value) and finite(expected),"bad_number")
  if b.kind=="transport" then
    check(field=="play_state" and row.play_state==expected and info.play_state==expected and
          ((expected==0 and value==1) or (expected==1 and value==0)),"transport_changed_or_unsupported")
    if value==1 then R.OnPlayButtonEx(project) else R.OnStopButtonEx(project) end
    local state=current()
    return {info=state,verified=state.play_state==value and state.project==info.project,
            readback={play_state=state.play_state}}
  end
  if b.kind=="tracks" then
    local k=mixer[field]
    check(k and same(row[field],expected) and same(R.GetMediaTrackInfo_Value(t,k),expected),"value_changed")
    check((field=="volume" and value>=0 and value<=4) or
          (field=="pan" and math.abs(value)<=1 and row.pan_mode~=6) or
          (field=="mute" and (value==0 or value==1)) or
          (field=="solo" and value%1==0 and value>=0 and value<=2 and expected<=2),"unsupported_value_or_mode")
    if same(expected,value) then return {verified=true,unchanged=true,info=info} end
    return commit(b,field,function()
      check(R.SetMediaTrackInfo_Value(t,k,value),"set_rejected")
      local read=R.GetMediaTrackInfo_Value(t,k)
      check(same(value,read),"readback_mismatch")
      return {track=b.track,field=field,value=read}
    end)
  end
  check(b.kind=="parameters" and field=="parameter" and value>=0 and value<=1,"wrong_parameter_target")
  local i=fxAt(t,b.fx)
  check(not R.TrackFX_GetOffline(t,i) and b.fx_name==fxName(t,i),"fx_changed")
  local param=paramRow(t,i,row.index)
  check(param.name==row.name and param.ident==row.ident and same(row.value,expected) and
        same(param.value,expected),"parameter_changed")
  check(not R.GetFXEnvelope(t,i,row.index,false),"parameter_envelope")
  if same(value,expected) then return {verified=true,unchanged=true,info=info} end
  return commit(b,"parameter",function()
    check(R.TrackFX_SetParamNormalized(t,i,row.index,value),"parameter_rejected")
    R.TrackFX_EndParamEdit(t,i,row.index)
    local r=paramRow(t,i,row.index)
    check(same(value,r.value),"parameter_quantized_or_changed")
    r.fx=b.fx
    return r
  end)
end
local function handle(a)
  check(a.session==id and a.client and #a.client==32,"wrong_session")
  check(tonumber(a.expires) and os.time()<=tonumber(a.expires) and tonumber(a.expires)<=os.time()+5,"expired_request")
  local info=current()
  if a.op=="status" then
    return {info=info,busy=owner~=nil and owner~=a.client,connected=true}
  end
  check(not owner or owner==a.client,"owned_by_another_client")
  if a.op=="detach" or a.op=="close" then
    check(a.op=="close" or owner==a.client,"not_attached")
    quit=true
    return {closed=true}
  end
  last=R.time_precise()
  if a.op=="read" then
    owner=a.client
    return readView(a,info)
  end
  check(owner==a.client,"read_first")
  if a.op=="undo" then
    stopped()
    allowWrite()
    local h=history
    tickets={}
    history=nil
    check(h and h.key==a.undo and h.info.project==info.project and h.info.revision==info.revision
          and R.Undo_CanUndo2(project)==h.title and (not h.entry or h.entry==R.Undo_GetCurEntry(project)),"undo_no_longer_on_top")
    return restore(h)
  end
  check(a.op=="set" or a.op=="add_fx","unsupported")
  return apply(a,info)
end
local function poll()
  local f=io.open(inbox,"rb")
  if not f then return end
  local data=f:read(8193)
  f:close()
  if not data or #data>8192 then return end
  local a={}
  for k,v in data:gmatch("([a-z]+)=([0-9a-f]*)\n") do
    if #v%2~=0 or a[k] then return end
    a[k]=(v:gsub("..",function(h) return string.char(tonumber(h,16)) end))
  end
  if not (a.nonce and #a.nonce==32 and a.nonce:match("^[0-9a-f]+$")) then return end
  -- Claim before any mutation. The client withdraws unclaimed requests on timeout.
  local claim=root..a.nonce..".claimed"
  if not os.rename(inbox,claim) then return end
  local claimed=io.open(claim,"rb")
  if not claimed then return end
  local bytes=claimed:read(8193)
  claimed:close()
  if bytes~=data then os.remove(claim) return end
  local ok,reply=pcall(handle,a)
  if not ok then reply={error=tostring(reply):sub(1,180)} end
  reply.nonce=a.nonce
  reply.session=id
  local payload=json(reply)
  if #payload<1048576 then publish(root..a.nonce..".out",payload) end
  os.remove(claim)
end
local nextCheck=0
local function tick()
  local now=R.time_precise()
  if now>=nextCheck then
    if now-last>900 or R.GetExtState(ns,"owner")~=id then return end
    nextCheck=now+0.10
    poll()
  end
  if not quit then R.defer(tick) end
end
R.SetExtState(ns,"owner",id,false)
R.atexit(function()
  if R.GetExtState(ns,"owner")==id then R.DeleteExtState(ns,"owner",false) end
  os.remove(ready)
end)
if R.set_action_options then R.set_action_options(5) end
if publish(ready,id.."\n"..action) then R.defer(tick) end
'''
