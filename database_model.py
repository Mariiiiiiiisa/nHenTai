import logging
from pathlib import Path  # 新增：用于定位本地 mongita 数据目录
import pymongo
import mongita

from settings import load_settings
from exceptions_model import (
    MongoDBError,
    SettingsError,  # 新增：脚本入口迁移前检查配置异常

)


class ConnectMongoDB:
    def __init__(self, spider, auto_migrate=True):
        # 初始化连接数据库
        self.settings = load_settings()
        self.switch = self.settings['switch']
        self.client = self.select_client()
        self.db = self.client['nHenTai']
        self.collection = self.db['nHenTai']
        self.spider = spider
        if auto_migrate and self.settings.get('migrate') == '1':
            self.migrate_from_mongita()

    def select_client(self):
        address = self.settings['mongoclient']
        if address:
            return pymongo.MongoClient(address)
        else:
            return mongita.MongitaClientDisk('mongo_data')

    # 新增：可选数据迁移——把本地 mongita(mongo_data) 中的数据迁移到 MongoDB
    def migrate_from_mongita(self, source_path='mongo_data'):
        """可选迁移：仅当当前连接的是 MongoDB 且本地存在 mongita 数据目录时执行。
        按业务字段 id 幂等覆盖写入（upsert），可重复执行；返回迁移条数，未迁移返回 0。"""
        # 当前是 mongita 本地存储模式，无需迁移
        if not isinstance(self.client, pymongo.MongoClient):
            logging.info('当前使用本地 mongita 存储，跳过数据迁移')
            return 0

        # 源目录：相对路径按当前工作目录解析（与 select_client 中 'mongo_data' 的解析方式一致）
        source_dir = Path(source_path)
        if not source_dir.is_absolute():
            source_dir = Path.cwd() / source_dir
        if not source_dir.is_dir():
            logging.info('未找到本地 mongita 数据目录（%s），跳过数据迁移', source_dir)
            return 0

        src_client = mongita.MongitaClientDisk(str(source_dir))
        try:
            src_collection = src_client['nHenTai']['nHenTai']
            count = 0
            for doc in src_collection.find({}):
                data = {k: v for k, v in doc.items() if k != '_id'}  # 去掉 mongita 的 _id，让 MongoDB 重新生成
                if 'id' not in data:
                    continue
                self.collection.replace_one({'id': data['id']}, data, upsert=True)
                count += 1
            logging.info('mongita -> MongoDB 迁移完成：共同步 %s 条，MongoDB 现有 %s 条',
                         count, self.collection.count_documents({}))
            return count
        except Exception as exc:
            raise MongoDBError(f"数据迁移异常: ({exc})") from exc
        finally:
            src_client.close()

    def get_data(self):
        # 检索未完成数据，返回生成器对象，元素是字典，需要遍历获取
        datas = self.collection.find({'status': 'uncompleted'})
        return datas

    def update_data(self, data):
        # 单次更新数据，将状态status的值更改为complete
        try:
            logging.info('开始更新数据')
            if data:
                self.collection.update_one({'id': data['id']}, {'$set': {'status': 'complete'}})
                logging.info('更新完成')
        except Exception as exc:
            raise MongoDBError(f"数据库更新异常: ({exc})") from exc

    # 解析json对象，获得favorite中的manga id
    def get_manga_data(self, message):
        result = message['result']  # 是一个列表，列表元素为字典，字典的键有：id、media_id、english_title、japanese_title、thumbnail、thumbnail_width、thumbnail_height、num_pages、num_favorites、tag_ids、blacklisted

        for dic in result:  # 删除无用数据
            dic['status'] = 'uncompleted'
            self.save_data(dic)  # 字典包含的键有id、media_id、japanese_title、english_title、num_pages、num_favorites、status

    def save_data(self, data):
        logging.info('开始存储数据')
        try:
            existing = self.collection.find_one({'id': data['id']})
            if existing:
                logging.info('数据已存在，跳过')
                pass
            else:
                if data:
                    self.collection.insert_one(data)
                    logging.info('存储成功')
        except Exception as exc:
            raise MongoDBError(f"数据存储异常: ({exc})") from exc


# 新增：直接运行本文件（python database_model.py）时执行 mongita -> MongoDB 数据迁移，无需手动写迁移代码
def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
    db = None
    try:
        settings = load_settings()
        if not settings['mongoclient']:
            msg = '未在 config.cfg 的 [database] mongoclient 中配置 MongoDB 连接地址，无法执行迁移（当前配置为本地 mongita）'
            logging.error(msg)
            print(msg)
            return 1

        # 显式传入脚本所在目录的 mongo_data 绝对路径，避免从其他工作目录运行脚本时找不到本地数据；
        # auto_migrate=False 避免 migrate=1 时在 __init__ 中按相对路径先跑一次，保证只执行一次且路径正确
        source_dir = str(Path(__file__).resolve().parent / 'mongo_data')
        db = ConnectMongoDB(spider=None, auto_migrate=False)  # 迁移不依赖 spider
        print('开始执行 mongita -> MongoDB 数据迁移...')
        count = db.migrate_from_mongita(source_path=source_dir)
        msg = f'数据迁移流程结束：本次共同步 {count} 条（重复执行按 id 覆盖，不会产生重复数据）'
        logging.info(msg)
        print(msg)
        return 0
    except (SettingsError, MongoDBError) as exc:
        logging.error('%s', exc)
        print(f'数据迁移失败：{exc}')
        return 1
    except Exception as exc:
        logging.error('数据迁移出现异常：%s', exc)
        print(f'数据迁移出现异常：{exc}')
        return 1
    finally:
        if db is not None:
            try:
                db.client.close()
            except Exception:
                pass


if __name__ == '__main__':
    raise SystemExit(main())