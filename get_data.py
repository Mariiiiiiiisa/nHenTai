import logging
import asyncio
import requests

from urllib.parse import urljoin
from motor.motor_asyncio import AsyncIOMotorClient
from download_image import RequestWithApi

logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(levelname)s: %(message)s')

api = 'nhk_h19Nn3ABFmEOP2l1gd6lBeHcfZHGZz6PZrd6Zl9Q754BdiEq'  # api在用户设置里面可以获取
gmail = 'wu738684554@gmail.com'


headers = {
    'Authorization': 'Key {}'.format(api),
    'Accept': 'application/json',      # 期望JSON
    'Accept-Encoding': 'gzip, deflate', # 压缩
    'Connection': 'keep-alive',
    'User-Agent': 'Myspider/0.1.0/{}'.format(gmail)
}  # 设置请求头

proxy = {'http': 'http://127.0.0.1:7890'}

domain = 'https://nhentai.net/'
favorite_url = urljoin(domain, '/api/v2/favorites')

client = AsyncIOMotorClient('mongodb://localhost:27017/')
db = client['nHenTai']
collection = db['nHenTai']


# 通过api端口访问数据
def request_with_api(url):
    logging.info('开始访问api端口')
    try:
        response = requests.get(url, headers=headers, proxies=proxy)
        if response.status_code == 200:
            logging.info('访问成功')
            return response.json()  # 返回字典对象

        elif response.status_code == 429:
            logging.info('响应异常，响应码为429')
            return request_with_api(url)

        else:
            raise logging.info('响应异常， 响应码为%s', response.status_code)
    except Exception:
        raise logging.info('请求异常，返回上级处理', exc_info=True)


# 解析json对象，获得favorite中的manga id
async def get_data(message):
    result = message['result']  # 是一个列表，列表元素为字典，字典的键有：id、media_id、english_title、japanese_title、thumbnail、thumbnail_width、thumbnail_height、num_pages、num_favorites、tag_ids、blacklisted

    for dic in result:  # 删除无用数据
        del dic['thumbnail']
        del dic['thumbnail_width']
        del dic['thumbnail_height']
        del dic['tag_ids']
        del dic['blacklisted']
        dic['status'] = 'uncompleted'

        await save_data(dic)  # 字典包含的键有id、media_id、japanese_title、english_title、num_pages、num_favorites、status


async def save_data(data):
    logging.info('开始存储数据')
    try:
        existing = await collection.find_one({'id': data['id']})
        if existing:
            logging.info('数据已存在，开始从书架中删除')
            spider = RequestWithApi()
            spider.delete_favorite(data)
        else:
            if data:
                await collection.insert_one(data)
                logging.info('存储成功')
    except Exception:
        raise logging.info('存储异常', exc_info=True)


async def main():
    message = request_with_api(favorite_url)
    await get_data(message)



if __name__ == '__main__':
    asyncio.run(main())