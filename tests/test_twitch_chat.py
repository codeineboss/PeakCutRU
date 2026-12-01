"""Twitch transport handshake, fragmented IRC, reconnect and secret-safe failures."""
import sys
import threading
import unittest
from unittest.mock import patch
sys.path.insert(0, '.')
from studio import twitch_chat as chat

class Connection:
    def __init__(self, rows): self.rows=iter(rows); self.sent=[]; self.closed=False
    def send(self, value): self.sent.append(value)
    def recv(self): return next(self.rows, '')
    def close(self): self.closed=True

class TwitchChat(unittest.TestCase):
    def test_fragmented_messages_and_ping_without_message_bodies(self):
        conn=Connection([':anon!u@h JOIN #test\r\nPING :server\r\n@id=1 :alice!a@h PRI',
                         'VMSG #test :private body\r\n:bob!b@h PRIVMSG #other :ignored\r\n',
                         ':carol!c@h PRIVMSG #test :second private body\r\n'])
        users=[]; ready=[]
        chat.consume(conn,'test','anon',lambda:len(users)==2,users.append,lambda:ready.append(True))
        self.assertEqual(conn.sent[:3],['PASS SCHMOOPIIE\r\n','NICK anon\r\n','JOIN #test\r\n'])
        self.assertIn('PONG :server\r\n',conn.sent)
        self.assertEqual(users,['alice','carol']); self.assertEqual(ready,[True])
        self.assertNotIn('private',str(users))
    def test_login_notice_is_not_reported_verbatim(self):
        with self.assertRaises(chat.Reconnect) as caught:
            chat.consume(Connection([':s NOTICE * :credential=secret\r\n']),'test','anon',lambda:False,lambda _:None,lambda:None)
        self.assertNotIn('secret',str(caught.exception))
    def test_reconnect_and_oversized_line(self):
        for payload in ('RECONNECT\r\n','x'*(chat.MAX_BUFFER+1)):
            with self.assertRaises(chat.Reconnect):
                chat.consume(Connection([payload]),'test','anon',lambda:False,lambda _:None,lambda:None)
    def test_channel_input_cannot_inject_irc(self):
        states=[]
        with patch.object(chat,'IRC') as factory:
            chat.run('channel\r\nJOIN #other',threading.Event(),lambda _:None,lambda *a:states.append(a))
        factory.assert_not_called(); self.assertFalse(states[-1][0])
    def test_failed_irc_falls_back_to_websocket_without_leaking_proxy(self):
        stop=threading.Event(); states=[]; users=[]
        conn=Connection([':s 366 anon #test :end\r\n:alice!a@h PRIVMSG #test :body\r\n'])
        def message(name): users.append(name); stop.set()
        with patch.object(chat,'getproxies',return_value={}), \
                patch.object(chat,'IRC',side_effect=OSError('proxy-user:secret@proxy')) as irc, \
                patch.object(chat,'WebSocket',return_value=conn) as ws, \
                patch.object(stop,'wait',return_value=False):
            chat.run('test',stop,message,lambda *a:states.append(a))
        self.assertEqual(irc.call_count,1); self.assertEqual(ws.call_count,1)
        self.assertEqual(users,['alice']); self.assertTrue(conn.closed)
        self.assertNotIn('secret',str(states))
        self.assertTrue(any(v[0] for v in states))
    def test_proxy_prefers_websocket(self):
        stop=threading.Event()
        conn=Connection([':alice!a@h PRIVMSG #test :body\r\n'])
        with patch.object(chat,'getproxies',return_value={'https':'https://user:secret@proxy'}), \
                patch.object(chat,'IRC') as irc, patch.object(chat,'WebSocket',return_value=conn):
            chat.run('test',stop,lambda _:stop.set(),lambda *a:None)
        irc.assert_not_called()

if __name__=='__main__': unittest.main()
