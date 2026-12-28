-- Isolated test supervisor. Only allowed in the disposable REAPER profile.
local R=reaper
local root=debug.getinfo(1,'S').source:sub(2):match('^(.*[/\\])')
local function norm(s) return s:gsub('\\','/'):lower() end
local function put(p,text)
  local f=assert(io.open(root..p,'wb'))
  f:write(text)
  f:close()
end
if norm(R.get_ini_file())~=norm(root..'profile/reaper.ini') or R.EnumProjects(1) then put('failed','profile') return end
local p,name=R.EnumProjects(-1)
if name~="" or R.CountTracks(p)~=0 then put('failed','expected empty disposable project') return end
for n=0,1 do
  R.InsertTrackAtIndex(n,false)
  R.GetSetMediaTrackInfo_String(R.GetTrack(p,n),"P_NAME","试音",true)
end
R.SetExtState("AnotherVendor.ReaperMcp","owner","untouched",false)
local t=R.GetTrack(p,0)
local ending=R.time_precise()+95
local function owns()
  local p2,file=R.EnumProjects(-1)
  return norm(R.get_ini_file())==norm(root..'profile/reaper.ini') and not R.EnumProjects(1)
         and p2==p and (file=="" or norm(file)==norm(root.."end.rpp"))
end
local function tick()
  if not owns() then put("failed","unexpected target") return end
  local f=io.open(root.."supervise.in","rb")
  local action=""
  if f then action=f:read("*a") f:close() os.remove(root.."supervise.in") end
  if action=="quit" or R.time_precise()>ending then
    local ok=R.GetExtState("AnotherVendor.ReaperMcp","owner")=="untouched"
    R.Main_SaveProjectEx(p,root.."end.rpp",8)
    put("end.txt",tostring(ok))
    if owns() and R.IsProjectDirty(p)==0 then R.Main_OnCommand(40004,0) end
    return
  elseif action=="target" then R.SetMediaTrackInfo_Value(R.GetTrack(p,0),"D_PAN",0.31)
  elseif action=="fxedit" then R.TrackFX_SetParamNormalized(R.GetTrack(p,0),1,0,.34)
  elseif action=="silent" then R.SetMediaTrackInfo_Value(R.GetTrack(p,1),"D_VOL",0.33)
  elseif action=="edit" then R.SetMediaTrackInfo_Value(R.GetTrack(p,1),"D_VOL",0.71) R.Undo_OnStateChangeEx2(p,"Different editor",-1,-1)
  elseif action=="auto" then R.SetTrackAutomationMode(R.GetTrack(p,0),3)
  elseif action=="reset" then R.SetTrackAutomationMode(R.GetTrack(p,0),0)
  elseif action=="info" then
    local tt=R.GetTrack(p,0)
    local s = string.format("%f\t%f\t%d\t%d\t%d", R.GetMediaTrackInfo_Value(tt,"D_VOL"),
     R.GetMediaTrackInfo_Value(tt,"D_PAN"),R.GetMediaTrackInfo_Value(tt,"B_MUTE"),
     R.GetMediaTrackInfo_Value(tt,"I_SOLO"),R.TrackFX_GetCount(tt))
    put("result.txt",s)
  elseif action=="duplicate" then
    local path=assert(io.open(root.."path","rb")) local name=path:read("*a") path:close()
    dofile(name)
  end
  if action~="" then put("handled",action) end
  R.defer(tick)
end
put("ok","ready")
R.defer(tick)
