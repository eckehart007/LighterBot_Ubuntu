"""Isolated localhost-only paper instance under lighterbot.service."""
import os,sys
if __name__=='__main__':
    if len(sys.argv)>1:raise SystemExit('Use CHECK.sh for offline tests; no command line overrides permitted.')
    os.environ.update(LIGHTERBOT_DATA='/var/lib/lighterbot335',LIGHTERBOT_V335='1',
                      LIGHTERBOT_LEGACY_TEST='0',LIGHTERBOT_OFFLINE='0',LIGHTERBOT_BACKFILL='1')
    import uvicorn
    uvicorn.run('app:app',host='127.0.0.1',port=8001,workers=1)
