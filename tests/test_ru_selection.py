"""The local scout owns text decisions, while the application owns valid clip timing."""
import os,sys,tempfile
from unittest.mock import patch
sys.path.insert(0,'.')
os.environ['PEAKCUT_DATA']=tempfile.mkdtemp(prefix='pc-selection-')
from studio import brain
lines=[{'s':10,'e':18,'text':'Один против троих, остался последний патрон.','loud':False},
       {'s':20,'e':28,'text':'Двоих снял гранатой, последнего пока не вижу.','loud':False},
       {'s':30,'e':40,'text':'Попал последней пулей! Раунд наш, получилось!','loud':True}]
base={'setup_line':0,'payoff_line':2,'complete':True,'payoff_quote':'Раунд наш',
      'score':90,'hook':'Последний патрон решил всё','title':'Раунд с последней пулей',
      'description':'Игрок выиграл раунд последней пулей.','hashtags':['раунд'],'reason':'Победа'}
def select(item):
    with patch.object(brain.ai,'provider',return_value='ollama'),patch.object(brain,'ask_ai',return_value=([item],'fake',1)):
        return brain._ask_selection('intro',lines,15,45,'test')[0]
assert select(base)[0]['start']==10 and select(base)[0]['end']==40
assert not select(dict(base,setup_line=-1))
assert not select(dict(base,payoff_line=99))
assert not select(dict(base,complete=False))
assert not select(dict(base,payoff_quote='Придуманная победа над боссом'))
assert select(dict(base,setup_line=2))[0]['end']==40  # context is borrowed from recorded lines, never the future
assert not select(dict(base,title='Last bullet wins'))
assert not select(dict(base,payoff_line=1,payoff_quote='последнего пока не вижу'))
print('Russian selection bounds, payoff evidence and language checks passed')
