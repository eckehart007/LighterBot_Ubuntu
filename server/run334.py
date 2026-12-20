"""Private localhost-only paper instance under lighterbot.service."""
import os
if __name__=='__main__':
    os.environ.update(LIGHTERBOT_DATA='/var/lib/lighterbot334',LIGHTERBOT_V334='1',
                      LIGHTERBOT_LEGACY_TEST='0',LIGHTERBOT_OFFLINE='0',LIGHTERBOT_BACKFILL='1')
    import uvicorn
    uvicorn.run('app:app',host='127.0.0.1',port=8001,workers=1)
