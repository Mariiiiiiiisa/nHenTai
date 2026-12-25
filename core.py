import time
import random

import logging

import requests
from requests import RequestException
from requests.exceptions import HTTPError

from urllib.parse import urljoin

from settings import load_settings
from database_model import ConnectMongoDB
from download_model import Downloader
from exceptions_model import (
    FavoriteError,
    DownloadError,
    RequestsError, NhentaiError,
)


logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(levelname)s: %(message)s')

domain = 'https://nhentai.net/'
favorite_url = urljoin(domain, '/api/v2/favorites')


class RequestWithApi:
    def __init__(self, min_interval=31):
        self.settings = load_settings()
        self.switch = self.settings['switch']
        self.api = self.settings.get('api_key')  # api在用户设置里面可以获取
        self.gmail = self.settings.get('mail')
        self.path = '/api/v2/galleries/{gallery_id}/download'
        self.delete_path = '/api/v2/galleries/{gallery_id}/favorite'
        self.headers = {
            'Authorization': 'Key {}'.format(self.api),
            'Accept': 'application/json',      # 期望JSON
            'Accept-Encoding': 'gzip, deflate',  # 压缩
            'Connection': 'keep-alive',
            'User-Agent': 'Myspider/0.1.0/{}'.format(self.gmail)
        }  # 设置请求头

        self.min_interval = min_interval
        self.last_request_time = 0  # 0值避免了首次请求的无效休眠

    def wait_for_interval(self, use_control=True):
        now = time.time()  # 获取当下的时间戳
        sleep_time = self.min_interval - (now - self.last_request_time)  # 第一次请求是sleep_time会是一个巨大的负数，从而避免了请求产生的无效休眠
        if sleep_time > 0:
            logging.info('休眠 %s 秒', sleep_time)
            time.sleep(sleep_time)
        self.last_request_time = time.time()

    def request_api_port(self, url, params=None):
        logging.info('开始访问api端口')
        attempt = 1
        try:
            # 原代码：429 重试是递归调用且没有 return，while 跑满后 else 必抛异常（重试成功也当失败）；
            # 另外只 sleep(1) 不遵守限流间隔，requests.get 也没有超时
            # response = requests.get(url, headers=self.headers)
            # if response.status_code == 200:
            #     logging.info('访问成功')
            #     return response.json()  # 返回字典对象
            # elif response.status_code == 429:
            #     while attempt <= 5:
            #         logging.info('响应异常，响应码为429')
            #         attempt += 1
            #         time.sleep(1)
            #         self.request_api_port(url)
            #     else:
            #         raise RequestsError(f"超出最大请求次数，请稍后重试")
            # else:
            #     raise RequestsError(f'响应异常， 响应码为{response.status_code}')

            # 新增：统一走限流间隔；429 改为带退避的循环重试，成功直接 return 结果
            while True:
                self.wait_for_interval()
                response = requests.get(url, headers=self.headers, params=params, timeout=30)
                if response.status_code == 200:
                    logging.info('访问成功')
                    return response.json()  # 返回字典对象
                elif response.status_code == 429:
                    logging.info('响应异常，响应码为429')
                    if attempt <= 5:
                        index_retreat(attempt)
                        attempt += 1
                        continue
                    raise RequestsError(f"超出最大请求次数，请稍后重试")
                else:
                    raise RequestsError(f'响应异常， 响应码为{response.status_code}')
        except RequestException as exc:
            raise RequestsError(f"api端口数据请求异常：({exc})") from exc
        except ValueError as exc:
            raise RequestsError(f"api端口响应解析异常：({exc})") from exc

    def delete_favorite(self, data, switch):
        # 原代码：
        # def delete_favorite(self, data, switch):
        #     # 访问api端口
        #     if switch == '1':
        #         logging.info('开始删除漫画')
        #         id = data['id']
        #         url = urljoin(domain, self.delete_path.format(gallery_id=id))
        #         try:
        #             response = requests.delete(url, headers=self.headers, timeout=30)
        #             response.raise_for_status()
        #             logging.info('删除成功')
        #         except RequestException as exc:
        #             raise FavoriteError(f'删除收藏异常: {exc}') from exc
        #     elif switch == '0':
        #         logging.info('删除收藏已禁用')
        # 原代码（本轮曾加过删除前限流，现按反馈去掉）：# 新增：删除收藏也走 31 秒限流（并更新 last_request_time），429 或网络异常做有限次数退避重试；
        # 新增：删除收藏不做额外限流等待，复用漫画下载之间已有的间隔；仅在 429 或网络异常时做有限次数退避重试。
        # 重试耗尽后抛 FavoriteError 交给 main 记录并保留 uncompleted 状态。
        if switch == '1':
            logging.info('开始删除漫画')
            id = data['id']
            url = urljoin(domain, self.delete_path.format(gallery_id=id))
            attempt = 1
            while True:
                try:
                    response = requests.delete(url, headers=self.headers, timeout=30)
                    if response.status_code == 429:
                        if attempt <= 3:
                            logging.info('删除收藏响应异常，响应码为429')
                            index_retreat(attempt, control=getattr(self, 'control', None))
                            attempt += 1
                            continue
                        raise FavoriteError(f'删除收藏超出最大重试次数（持续 429 限流）：id={id}')
                    response.raise_for_status()
                    logging.info('删除成功')
                    return
                except FavoriteError:
                    raise
                except RequestException as exc:
                    if attempt <= 3:
                        logging.warning('删除收藏请求异常，准备重试（第 %s 次）：%s', attempt, exc)
                        index_retreat(attempt, control=getattr(self, 'control', None))
                        attempt += 1
                        continue
                    raise FavoriteError(f'删除收藏异常: {exc}') from exc
        elif switch == '0':
            logging.info('删除收藏已禁用')

    def call_download(self, data):
        last_reason = '下载失败'
        self.last_error = None
        retries = 1
        while True:
            try:
                logging.info('开始解析url')
                id = data['id']
                server_url = urljoin(domain, self.path.format(gallery_id=id))
                self.wait_for_interval()
                try:
                    response = requests.post(url=server_url, headers=self.headers,
                                             params={'gallery_id': id, 'format': 'zip'}, timeout=30)
                    response.raise_for_status()
                    download_url = response.json()['url']
                except RequestException as exc:
                    last_reason = f'表单请求异常: ({exc})'
                    if retries <= 3:
                        index_retreat(retries, control=getattr(self, 'control', None))
                        retries += 1
                        continue
                    else:
                        raise RequestsError(last_reason) from exc
                except (KeyError, ValueError) as exc:
                    last_reason = f'表单响应解析异常: ({exc})'
                    if retries <= 3:
                        index_retreat(retries, control=getattr(self, 'control', None))
                        retries += 1
                        continue
                    else:
                        raise RequestsError(last_reason) from exc

                logging.info('解析完成，开始下载')
                downloader = Downloader()
                downloader.download_manga(data, download_url=download_url, headers=self.headers)
                return True  # 新增：下载成功

            except NhentaiError as exc:
                last_reason = str(exc)
                logging.error(f'下载异常: ({exc})')
                if retries <= 3:
                    index_retreat(retries, control=getattr(self, 'control', None))
                    retries += 1
                    continue
                else:
                    self.last_error = f'{last_reason}；重试次数耗尽，下载失败'
                    logging.error(f'重试次数耗尽，下载失败，跳过（{self.last_error}）')
                    return False


def index_retreat(retries, control=None):
    wait = 3 ** retries + random.uniform(3, 5)
    logging.info('等待 %s 秒后重试', wait)
    if control is not None:
        control.rest_wait(wait)
    else:
        time.sleep(wait)


def main():
    try:
        spider = RequestWithApi()
        connector = ConnectMongoDB(spider)
        page = 1
        while True:
            raw_data = spider.request_api_port(favorite_url, params={'page': page})
            connector.get_manga_data(raw_data)  # 存储收藏数据
            total_pages = int(raw_data.get('num_pages') or 1)
            logging.info('收藏列表第 %s/%s 页存储完成', page, total_pages)
            # 到达最后一页，或本页无数据（防止接口页数异常时死循环）则结束
            if page >= total_pages or not raw_data.get('result'):
                break
            page += 1

        datas = connector.get_data()  # 从mongodb中读取数据

        pending_delete = []
        for data in datas:
            try:
                if not spider.call_download(data):
                    reason = getattr(spider, 'last_error', '') or '重试次数耗尽，下载失败'
                    logging.error(f"下载失败，跳过，保留收藏：id={data.get('id')}（{reason}）")
                    continue
            except NhentaiError as exc:
                logging.error(f"下载失败，跳过：（{exc}）")
                continue

            favorite_switch = spider.switch
            try:
                spider.delete_favorite(data, switch=favorite_switch)  # 删除下载完成的漫画
            except NhentaiError as exc:
                logging.error(f'收藏删除失败，保留未完成状态：（{exc}）')
                pending_delete.append(data)
                continue
            try:
                connector.update_data(data)
            except NhentaiError as exc:
                logging.error(f"数据库状态更新失败（id={data.get('id')}，请留意本地状态）：（{exc}）")

        if pending_delete:
            logging.info('开始补删 %s 部已下载漫画的收藏（不重复下载）', len(pending_delete))
            for data in pending_delete:
                try:
                    spider.delete_favorite(data, switch=spider.switch)
                    connector.update_data(data)
                    logging.info(f'补删收藏成功：id={data.get("id")}')
                except NhentaiError as exc:
                    logging.error(f'补删收藏仍失败，保留 uncompleted 下次运行再处理：id={data.get("id")}（{exc}）')
    except NhentaiError as exc:
        logging.error(exc)
    except KeyboardInterrupt:
        logging.info('用户中断，程序退出')
    except Exception as exc:
        logging.exception(f'预期之外的错误：（{exc}）')


if __name__ == '__main__':
    main()