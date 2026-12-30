import json
p='data/tasks/tasks.json'
ts=json.load(open(p,encoding='utf-8'))
for t in ts:
    if t['id']=='task_1796955041' and 'wechat' not in t.get('push_channel',[]):
        t['push_channel'].append('wechat'); print('WIRED:', t['name'])
json.dump(ts,open(p,'w',encoding='utf-8'),ensure_ascii=False,indent=2)
