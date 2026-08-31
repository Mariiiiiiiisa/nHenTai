import re
import time
import random

import logging
import pymongo
import requests

from urllib.parse import urljoin


logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(levelname)s: %(message)s')

domain = 'https://nhentai.net/'


class RequestWithApi:
    def __init__(self, min_interval=31):
        self.proxy = {'http' :'http://127.0.0.1:7890'}
        self.api = 'nhk_h19Nn3ABFmEOP2l1gd6lBeHcfZHGZz6PZrd6Zl9Q754BdiEq'  # api在用户设置里面可以获取
        self.gmail = 'wu738684554@gmail.com'
        self.path = '/api/v2/galleries/{gallery_id}/download'
        self.delete_path = '/api/v2/galleries/{gallery_id}/favorite'
        self.headers = {
            'Authorization': 'Key {}'.format(self.api),
            'Accept': 'application/json',      # 期望JSON
            'Accept-Encoding': 'gzip, deflate', # 压缩
            'Connection': 'keep-alive',
            'User-Agent': 'Myspider/0.1.0/{}'.format(self.gmail)
        }  # 设置请求头

        self.min_interval = min_interval
        self.last_request_time = 0  # 0值避免了首次请求的无效休眠

    def wait_for_interval(self):
        now = time.time()  # 获取当下的时间戳
        sleep_time = self.min_interval - (now - self.last_request_time)  # 第一次请求是sleep_time会是一个巨大的负数，从而避免了请求产生的无效休眠
        if sleep_time > 0:
            logging.info('休眠 %s 秒', sleep_time)
            time.sleep(sleep_time)
        self.last_request_time = time.time()

    def delete_favorite(self, data):
        # 访问api端口
        logging.info('开始请求端口')
        id = data['id']
        url = urljoin(domain, self.delete_path.format(gallery_id=id))
        try:
            response = requests.delete(url, headers=self.headers, proxies=self.proxy)
            if response.status_code == 200:
                logging.info('删除成功')
            else:
                raise logging.info('响应异常，响应码为 %s', response.status_code, exc_info=True)

        except Exception:
            logging.info('删除异常，请手动删除')

    def downloader(self, data):
        # 文件下载
        try:
            logging.info('开始解析url')
            id = data['id']
            server_url = urljoin(domain, self.path.format(gallery_id=id))

            self.wait_for_interval()

            response = requests.post(url=server_url, headers=self.headers, proxies=self.proxy, params={'gallery_id': id, 'format': 'zip'})
            download_url = response.json()['url']

            logging.info('解析完成，开始下载')
            attempt = 1
            zip_result = requests.get(url=download_url, stream=True, headers=self.headers, proxies=self.proxy)
            if zip_result.status_code == 200:
                logging.info('响应成功')
                save_data(zip_result, data)

            elif zip_result.status_code == 429:
                logging.info('响应异常，响应码429，触发避退')
                if attempt < 3:
                    attempt += 1
                    wait = 3 ** attempt + random.uniform(3, 5)
                    logging.info('请等待 %s 秒', wait)
                    time.sleep(wait)
                    self.downloader(data)
                else:
                    raise logging.info('次数耗尽，响应失败')

            else:
                raise logging.info('抛出异常，响应失败，响应码 %s', zip_result.status_code, exc_info=True)

        except Exception:
            logging.info('请求异常', exc_info=True)
            retries = 1
            if retries < 3:
                retries += 1
                wait = 3 ** retries + random.uniform(3, 5)
                logging.info('等待 %s 秒后重试', wait)
                time.sleep(wait)
                self.downloader(data)
            else:
                raise logging.info('重试次数耗尽，请求失败')


class ConnectMongoDB:
    def __init__(self):
        # 初始化连接数据库
        self.client = pymongo.MongoClient('mongodb://localhost:27017/')
        self.db = self.client['nHenTai']
        self.collection = self.db['nHenTai']

    def get_data(self):
        # 检索未完成数据，返回生成器对象，元素是字典，需要遍历获取
        datas = self.collection.find({'status': 'uncompleted'})
        return datas

    def update_data(self, data):
        # 单次更新数据，将状态status的值更改为complete
        try:
            logging.info('开始更新数据')
            if data:
                self.collection.update_one({'id': data['id']}, {'$set': {'status': 'complete'}}, upsert=True)
                logging.info('更新完成')
        except Exception:
            raise logging.info('数据更新异常', exc_info=True)


def save_data(zip_result, data):
    try:
        logging.info('开始下载')
        title = data['japanese_title'] if data['japanese_title'] else data['english_title']
        result_title = modify_title(title)
        if zip_result:
            with open('F:\\nhentai\\{}.zip'.format(result_title), 'wb') as file:
                for chunk in zip_result.iter_content(chunk_size=8190):  # 流式下载
                    if chunk:  # 过滤空块
                        file.write(chunk)
        else:
            raise logging.info('文件为空')
    except Exception:
        raise logging.info('下载异常，结束下载', exc_info=True)


def modify_title(title):  # 修改文件名称问题
    # 定义不允许的字符模式
    illegal_chars = r'[<>:"/\\|?*]'

    # 将非法字符替换为空格
    file_name = re.sub(illegal_chars, ' ', title)

    if "\n" in file_name:
        filename = re.sub("\n", " ", file_name)
        return filename
    else:
        return file_name



def main():
    connector = ConnectMongoDB()
    datas = connector.get_data()

    spider = RequestWithApi()

    for data in datas:
        spider.downloader(data)
        connector.update_data(data)
        spider.delete_favorite(data)  # 删除下载完成的漫画


if __name__ == '__main__':
    main()