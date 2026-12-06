local urlparse = require("socket.url")
local http = require("socket.http")
local https = require("ssl.https")
local cjson = require("cjson")

local item_dir = os.getenv("item_dir")
local warc_file_base = os.getenv("warc_file_base")
local item_map_raw = os.getenv("item_map") or "{}"
local ok_map, item_map = pcall(cjson.decode, item_map_raw)
if not ok_map or type(item_map) ~= "table" then
  item_map = {}
end

local item_type = nil
local item_value = nil
local item_name = nil
local item_user = nil

local downloaded = {}
local addedtolist = {}
local abortgrab = false
local killgrab = false
local logged_response = false
local logged_temp_unavailable = false
local ids = {}

local bad_items = {}
local retry_url = false
local tries = 0
local is_initial_url = true
local discovered_outlinks = {}
local url_item = {}
local aborted_items = {}
local url_tries = {}

local NOT_FOUND_GB = "<title>404\210\179\195\230</title>"
local LOGIN_GB = "<title>\211\195\187\167\181\199\194\188</title>"
local NOT_FOUND_UTF8 = "<title>404页面</title>"
local LOGIN_UTF8 = "<title>用户登录</title>"
local BOOTSTRAP_COOKIE = "_Z3nY0d4C_=37XgPK9h"

local function is_internal_host(host)
  if not host or host == "" then
    return true
  end
  host = string.lower(host)
  return host == "19lou.com" or string.match(host, "%.19lou%.com$") ~= nil
      or host == "19louimg.com" or string.match(host, "%.19louimg%.com$") ~= nil
end

local function extract_outlinks(text)
  if not text or text == "" then
    return
  end
  for u in string.gmatch(text, [=[https?://[^%s<>'")%]]+]=]) do
    u = string.gsub(u, [=[[%)%.,;:!%?'" ]+$]=], "")
    local host = string.match(u, "^https?://([^/:]+)")
    if host and not is_internal_host(host) then
      discovered_outlinks[u] = true
    end
  end
end

abort_item = function(item)
  if not item then
    item = item_name
  end
  if item then
    aborted_items[item] = true
    if item == item_name then
      abortgrab = true
    end
    if not bad_items[item] then
      io.stdout:write("Aborting item " .. tostring(item) .. ".\n")
      io.stdout:flush()
      bad_items[item] = true
    end
  end
end

kill_grab = function(item)
  io.stdout:write("Aborting crawling.\n")
  killgrab = true
end

read_file = function(file)
  if file then
    local f = io.open(file, "rb")
    if not f then
      return nil
    end
    local data = f:read("*all")
    f:close()
    return data
  end
  return nil
end

processed = function(url)
  if downloaded[url] or addedtolist[url] then
    return true
  end
  return false
end

find_item = function(url)
  local raw = item_map[url]
  if not raw and string.sub(url, 1, 12) == "item-name://" then
    raw = string.sub(url, 13)
  end
  if raw then
    local fid, tid = string.match(raw, "^thread:(%d+):(%d+)$")
    if fid and tid then
      return {["type"] = "thread", ["value"] = fid .. ":" .. tid, ["raw"] = raw}
    end
  end
  -- See newsmth: redirect attribution must run for every URL in a batch.
  local fid, tid = string.match(url, "^https?://[%w%-%.]*19lou%.com/forum%-(%d+)%-thread%-(%d+)%-%d+%-1%.html")
  if fid and tid then
    return {["type"] = "thread", ["value"] = fid .. ":" .. tid, ["raw"] = "thread:" .. fid .. ":" .. tid}
  end
  return nil
end

set_item = function(url)
  if url_item[url] then
    local owner = url_item[url]
    if owner ~= item_name then
      item_name = owner
      abortgrab = (aborted_items[owner] == true)
    end
    return
  end
  found = find_item(url)
  if found then
    item_type = found["type"]
    item_value = found["value"]
    item_name_new = found["raw"]
    url_item[url] = item_name_new
    if item_name_new ~= item_name then
      ids[item_value] = true
      retry_url = false
      tries = 0
      is_initial_url = true
      item_name = item_name_new
      abortgrab = (aborted_items[item_name] == true)
      print("Archiving item " .. item_name)
    end
  end
end

allowed = function(url, parenturl)
  if not url or string.match(url, "^mailto:") or string.match(url, "^javascript:") then
    return false
  end
  local host = string.match(url, "^https?://([^/:]+)")
  if not host then
    return false
  end
  host = string.lower(host)
  if host == "19lou.com" or string.match(host, "%.19lou%.com$")
     or host == "19louimg.com" or string.match(host, "%.19louimg%.com$") then
    return true
  end
  return false
end

wget.callbacks.download_child_p = function(urlpos, parent, depth, start_url_parsed, iri, verdict, reason)
  return false
end

local function is_skip_img(url)
  local low = string.lower(url)
  return string.find(low, "/static/", 1, true)
      or string.find(low, "logo", 1, true)
      or string.find(low, "favicon", 1, true)
      or string.find(low, "blank.gif", 1, true)
      or string.find(low, "pixel.gif", 1, true)
end

wget.callbacks.get_urls = function(file, url, is_css, iri)
  local urls = {}
  downloaded[url] = true
  local owner = url_item[url] or item_name
  if owner and aborted_items[owner] then
    return urls
  end

  local html = read_file(file)
  if not html or #html == 0 then
    return urls
  end

  local fid, tid, pnum = string.match(url, "^https?://[%w%-%.]*19lou%.com/forum%-(%d+)%-thread%-(%d+)%-(%d+)%-1%.html")
  if fid and tid and pnum then
    extract_outlinks(html)
    local seen = {}
    local function queue_url(u, is_img)
      if not u or u == "" then
        return
      end
      u = string.gsub(string.gsub(u, "&amp;", "&"), " ", "%%20")
      if string.sub(u, 1, 2) == "//" then
        u = "https:" .. u
      end
      if seen[u] or processed(u) then
        return
      end
      if not allowed(u, url) then
        return
      end
      if is_img and is_skip_img(u) then
        return
      end
      seen[u] = true
      addedtolist[u] = true
      url_item[u] = owner
      if is_img then
        table.insert(urls, {url = u})
      else
        table.insert(urls, {url = u, headers = {["Cookie"] = BOOTSTRAP_COOKIE}})
      end
    end

    if tonumber(pnum) == 1 then
      local max_page = tonumber(string.match(html, 'data%-maxPage="(%d+)"')) or 1
      for p = 2, max_page do
        queue_url(string.format("https://www.19lou.com/forum-%s-thread-%s-%d-1.html", fid, tid, p), false)
      end
    end

    for img in string.gmatch(html, '[sS][rR][cC]=["\'](https?://[^"\'%s>]+)["\']') do
      queue_url(img, true)
    end
    for img in string.gmatch(html, '[sS][rR][cC]=["\'](//[^"\'%s>]+)["\']') do
      queue_url(img, true)
    end
    for img in string.gmatch(html, 'data%-src=["\'](https?://[^"\'%s>]+)["\']') do
      queue_url(img, true)
    end
    for img in string.gmatch(html, 'data%-original=["\'](https?://[^"\'%s>]+)["\']') do
      queue_url(img, true)
    end
  end

  return urls
end

wget.callbacks.write_to_warc = function(url, http_stat)
  local status_code = http_stat["statcode"]
  set_item(url["url"])
  local owner = url_item[url["url"]] or item_name
  if not owner then
    abort_item()
    return false
  end
  if aborted_items[owner] then
    return false
  end

  local is_thread = string.match(url["url"], "/forum%-%d+%-thread%-%d+%-%d+%-1%.html") ~= nil
  if status_code == 404 or status_code == 410 then
    if is_thread then
      retry_url = false
      return false
    end
    return false
  end

  if status_code == 429 or status_code >= 500 or status_code == 0 then
    retry_url = true
    return false
  end

  if status_code ~= 200 then
    if is_thread then
      retry_url = true
    end
    return false
  end

  local html = read_file(http_stat["local_file"]) or ""
  if is_thread then
    if string.find(html, NOT_FOUND_GB, 1, true) or string.find(html, NOT_FOUND_UTF8, 1, true) then
      retry_url = false
      return false
    end
    if string.find(html, LOGIN_GB, 1, true) or string.find(html, LOGIN_UTF8, 1, true) then
      retry_url = false
      return true
    end
  end

  retry_url = false
  url_tries[url["url"]] = 0
  return true
end

wget.callbacks.httploop_result = function(url, err, http_stat)
  local status_code = http_stat["statcode"]
  local url_str = url["url"]
  if killgrab then
    return wget.actions.ABORT
  end
  if string.sub(url_str, 1, 12) == "item-name://" then
    set_item(url_str)
    return wget.actions.EXIT
  end
  set_item(url_str)
  local owner = url_item[url_str] or item_name
  if owner and aborted_items[owner] then
    abort_item(owner)
    return wget.actions.EXIT
  end
  if retry_url or status_code == 0 or status_code == 429 or status_code >= 500 then
    retry_url = false
    local t = (url_tries[url_str] or 0) + 1
    url_tries[url_str] = t
    tries = t
    if t > 5 then
      url_tries[url_str] = 0
      tries = 0
      abort_item(owner)
      return wget.actions.EXIT
    end
    local sleep_time = math.max(2, math.random(
      math.floor(math.pow(2, t - 0.5)),
      math.floor(math.pow(2, t))
    ))
    os.execute("sleep " .. sleep_time)
    return wget.actions.CONTINUE
  end
  downloaded[url_str] = true
  url_tries[url_str] = 0
  tries = 0
  return wget.actions.NOTHING
end

wget.callbacks.finish = function(start_time, end_time, wall_time, numurls, total_downloaded_bytes, total_multi_items)
  local bad_items_file = item_dir .. "/" .. warc_file_base .. "_bad-items.txt"
  local f = io.open(bad_items_file, "w")
  if f then
    for k, _ in pairs(bad_items) do
      f:write(k .. "\n")
    end
    f:close()
  end

  local urls_key = os.getenv("LOU19_URLS_BACKFEED_KEY")
  if urls_key and urls_key ~= "" then
    local payload = nil
    local count = 0
    for item, _ in pairs(discovered_outlinks) do
      payload = payload and (payload .. "\0" .. item) or item
      count = count + 1
      if count == 1000 then
        https.request("https://legacy-api.arpa.li/backfeed/legacy/" .. urls_key, payload .. "\0")
        payload = nil
        count = 0
      end
    end
    if payload then
      https.request("https://legacy-api.arpa.li/backfeed/legacy/" .. urls_key, payload .. "\0")
    end
  end
end

wget.callbacks.before_exit = function(exit_status, exit_status_string)
  if killgrab then
    return wget.exits.IO_FAIL
  end
  return exit_status
end
