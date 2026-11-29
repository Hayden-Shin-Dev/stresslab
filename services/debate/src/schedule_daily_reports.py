"""Weekday end-of-day report trigger. Repeated deliveries are idempotent by user/date."""
import json
import os
import urllib.request


def main():
    request = urllib.request.Request(os.environ['API_URL'].rstrip('/')+'/internal/daily-reports',
        data=b'{}',method='POST',headers={'Content-Type':'application/json','X-Scheduler-Key':os.environ['SCHEDULER_KEY']})
    with urllib.request.urlopen(request,timeout=230) as response:
        result=json.loads(response.read())
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    main()
