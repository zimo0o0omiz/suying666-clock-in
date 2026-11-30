# -*- coding: utf-8 -*-
import datetime
import os
import re
import sys
import time
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

import geetest_v3

# server酱key
key = ''
# 账号
email = ''
# 密码
passwd = ''
# session
session = requests.session()

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0')
CH = '"Chromium";v="158", "Not.A/Brand";v="24", "Microsoft Edge";v="158"'
BASE_HEADERS = {
    'User-Agent': UA,
    'Accept-Encoding': 'gzip, deflate',
    'Accept-Language': 'zh-CN,zh;q=0.9',
    'sec-ch-ua': CH,
    'sec-ch-ua-mobile': '?0',
    'sec-ch-ua-platform': '"Windows"',
}
NAV_HEADERS = dict(BASE_HEADERS,
                   Accept='text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                   **{'Upgrade-Insecure-Requests': '1', 'Sec-Fetch-Site': 'none',
                      'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-User': '?1',
                      'Sec-Fetch-Dest': 'document'})


# 站点的 ge_ua 安全验证：GET 拿 ge_ua_p → 计算 sum → POST 换 ge_ua_key
def ge_ua(host):
    res = session.get(url=host, headers=NAV_HEADERS, timeout=30)
    n = session.cookies.get('ge_ua_p')
    if not n:
        raise Exception('未拿到 ge_ua_p')
    nonce = int(re.search(r'var nonce = (\d+);', res.text).group(1))
    a = sum(ord(d) * (nonce + i) for i, d in enumerate(n) if d.isalnum())
    print('sum', a, 'nonce', nonce)
    session.post(host, data={'sum': a, 'nonce': nonce}, headers=dict(BASE_HEADERS, **{
        'Host': urlparse(host).netloc,
        'X-GE-UA-Step': 'prev',
        'Content-Type': 'application/x-www-form-urlencoded',
        'Accept': '*/*',
        'Origin': host,
        'Sec-Fetch-Site': 'same-origin',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Dest': 'empty',
        'Referer': host + '/',
        'Cookie': 'ge_ua_p=' + n,
    }), timeout=30)
    # ge_ua_key cookie 有下发延迟，等它生效
    time.sleep(6)


# 登陆：ge_ua 安全验证 → 极验 v3 纯协议过滑块 → POST /auth/login
def login(host):
    ge_ua(host)
    login_headers = {
        'Accept': 'application/json, text/javascript, */*; q=0.01',
        'Accept-Encoding': 'gzip, deflate',
        'Accept-Language': 'zh-CN,zh;q=0.9',
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
        'Origin': host,
        'Referer': host + '/auth/login',
        'User-Agent': UA,
        'X-Requested-With': 'XMLHttpRequest',
        'sec-ch-ua': CH,
        'sec-ch-ua-mobile': '?0',
        'sec-ch-ua-platform': '"Windows"',
    }
    last_err = ''
    for attempt in range(1, 6):
        try:
            # 每次重试都重新拉登录页，拿新的 gt / challenge
            login_t = time.time()
            page = session.get(host + '/auth/login', timeout=30, headers=dict(
                NAV_HEADERS, Referer=host + '/', **{'Sec-Fetch-Site': 'same-origin'}))
            m_gt = re.search(r'gt: "([0-9a-f]+)"', page.text)
            m_ch = re.search(r'challenge: "([0-9a-f]+)"', page.text)
            if not (m_gt and m_ch):
                raise Exception('登录页未找到 gt/challenge')
            gt, ch = m_gt.group(1), m_ch.group(1)
            print('极验第 %d 次: gt=%s challenge=%s' % (attempt, gt, ch))

            new_ch, validate = geetest_v3.solve(session, gt, ch, login_t, log=print)
            if not validate:
                last_err = '极验未通过'
                print(last_err + '，重试')
                time.sleep(2)
                continue
            print('极验通过: challenge=%s validate=%s' % (new_ch, validate))

            params = {
                'email': email,
                'passwd': passwd,
                'code': '',
                'remember_me': 'on',
                'geetest_challenge': new_ch,
                'geetest_validate': validate,
                'geetest_seccode': validate + '|jordan',
            }
            res = session.post(url=host + '/auth/login', headers=login_headers,
                               data=params, timeout=30)
            j = res.json()
            msg = j.get('msg', '')
            print(msg)
            if j.get('ret') == 1 or msg == '登录成功':
                return after_login(host)
            last_err = msg or str(j)
        except Exception as e:
            last_err = str(e)
            print('登录异常:', e)
        time.sleep(2)
    raise Exception('登录失败: %s' % last_err)


# 登录成功后的后续处理：更新 hosts.txt、抓取账号统计信息
def after_login(host):
    headers = dict(BASE_HEADERS,
                   Accept='text/html,application/xhtml+xml,application/xml;q=0.9,'
                          'image/avif,image/webp,image/apng,*/*;q=0.8,'
                          'application/signed-exchange;v=b3;q=0.7')
    html = session.get('{}/user'.format(host), headers=headers, timeout=30).text
    soup = BeautifulSoup(html, 'lxml')
    hosts = set()
    for i in soup.find_all('h6'):
        if '购买地址' not in i.text:
            a = i.find('a', text=re.compile('http.*'))
            if a and re.search(r'[一-龥]', a.text) is None:
                hosts.add(a.text)
    with open('hosts.txt', 'w', encoding='utf-8') as f:
        for i in hosts:
            f.write('{}\n'.format(i))
    print('更新hosts.txt完成')
    # 获取登陆信息
    ret = ''
    statistics = soup.find_all(class_='card card-statistic-2')
    for i in statistics:
        for j in i.text.split('\n'):
            if len(j) > 1:
                a = j.replace('\n', '').replace('\r', '').replace('升级套餐', '').strip()
                ret += a + ' '
        ret += '\n\n'
    return ret


# 速鹰666签到领流量
def clockIn(host):
    url = '{}/user/checkin'.format(host)
    headers = {
        'Accept': 'application/json, text/javascript, */*; q=0.01',
        # 不能声明 br：requests 未装 brotli，收到 brotli 响应无法解压，json() 会失败
        'Accept-Encoding': 'gzip, deflate',
        'Accept-Language': 'zh-CN,zh;q=0.9',
        'Content-Length': '0',
        'Origin': host,
        'Referer': '{}/user'.format(host),
        'User-Agent': UA,
        'X-Requested-With': 'XMLHttpRequest',
    }
    res = session.post(url=url, headers=headers, timeout=30)
    json = res.json()
    print(json)
    return json


def sendMessage(msg):
    # print(msg)
    if key:
        res = requests.post(
            url='https://sc.ftqq.com/' + key + '.send',
            data={
                'title': '速鹰666自动签到结果通知',
                'desp': msg
            },
            timeout=30
        )
        # print(res.text)


def main_handler(event, context):
    hosts = [i.strip() for i in open('hosts.txt', 'r', encoding='utf-8').readlines()]
    ok = False
    for host in hosts:
        try:
            print('try', host)
            lmsg = login(host)
            json = clockIn(host)
            ok = True
            msg = json['msg']
            ret = json['ret']
            # print(lmsg + '今日签到 ' + msg)
            if ret == 1:
                sendMessage(lmsg + '今日签到 ' + msg)
                break
            else:
                break
        except Exception as e:
            print(e)
    # 当没有更新hosts时，保留原有的hosts
    hosts2 = [i.strip() for i in open('hosts.txt', 'r', encoding='utf-8').readlines()]
    if not hosts2:
        with open('hosts.txt', 'w', encoding='utf-8') as f:
            for i in hosts:
                f.write('{}\n'.format(i))
    # 所有域名都没登录/签到成功时，以非 0 退出，让 Actions 明确报红
    if not ok:
        print('所有域名均登录/签到失败')
        sys.exit(1)



if __name__ == '__main__':
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    if len(sys.argv) != 4:
        print('usage:python3 {} "email" "passwd" "key"'.format(sys.argv[0]))
        exit()
    print(datetime.datetime.now())
    email, passwd, key = sys.argv[1:]
    if (not len(email)) or (not len(passwd)):
        print('email or passwd is null')
        exit()
    main_handler({}, {})
