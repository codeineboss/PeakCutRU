"""Old and new system notifications read in Russian without changing user text or ownership."""
import os
import sys
import tempfile
from unittest.mock import patch
sys.path.insert(0,'.')


def check(name,ok):
    if not ok: raise AssertionError(name)
    print('PASS '+name)


def main(folder):
    os.environ.update(PEAKCUT_DATA=folder,DATABASE_URL='',PEAKCUT_PROFILE='ru',PEAKCUT_ACCOUNTS='0')
    from studio import auth,config,ctx,db,notices
    db.init()
    try:
        uid=auth.local_user().id
        with ctx.as_user(uid):
            with patch.object(config,'RUSSIAN_PROFILE',False):
                notices.add(uid,'update','PeakCut has been updated',"Tap to see what's new.",'/whats-new',ref='test-release')
                notices.add(uid,'clips','2 clips ready','My English Stream Title','/app/videos')
                notices.add(uid,'clips','A user title: clips ready','Original user words','/app/videos')
                notices.add(uid,'live','StRoGo went live on Twitch, recording started.')
            items=notices.mine()['items']
            update=next(n for n in items if n['kind']=='update')
            check('saved English release notice is localized',update['title']=='PeakCut обновлён' and 'Нажмите' in update['body'])
            check('release opens this app update settings',update['link']=='/app/settings/updates')
            check('clip count is localized while the video title is kept',any(n['title']=='Готовых клипов: 2' and n['body']=='My English Stream Title' for n in items))
            check('unknown user content is not translated',any(n['title']=='A user title: clips ready' and n['body']=='Original user words' for n in items))
            check('streamer name and platform are preserved',any(n['title']=='StRoGo в эфире на Twitch. Запись началась.' for n in items))
            before=notices.mine()['unread'];notices.read_all()
            check('reading notices still clears the original unread state',before==4 and notices.mine()['unread']==0)
            notices.add(uid,'update','PeakCut has been updated',"Tap to see what's new.",'/whats-new',ref='test-release')
            check('localization does not duplicate a release',len(notices.mine()['items'])==4)
        with ctx.as_user('another_user'):
            check('another owner cannot read these notices',notices.mine()['items']==[])
        check('Telegram recording text can use the same Russian wording',notices.localized('live','recording finished for StRoGo: 3 clips, 5 min.')[0]=='Запись StRoGo завершена. Клипов: 3, длительность: 5 мин.')
    finally:
        db.engine.dispose()


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='pc-ru-notices-') as folder:
        main(folder)
