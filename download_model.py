import random
import time
import re
import os

import requests
import logging
from requests import RequestException


from settings import load_settings
from exceptions_model import (
    RequestsError,
    DownloadError,
)


class Downloader:
    def __init__(self):
        self.settings = load_settings()
        self.path = self.settings['path']
        self.attempt = 1
        # 新增：下载目录不存在时自动创建，避免 open() 直接抛 FileNotFoundError
        os.makedirs(self.path, exist_ok=True)

    def download_manga(self, data, download_url, headers):
        try:
            zip_result = requests.get(url=download_url, stream=True, headers=headers, timeout=(10, 60))

            # 新增：429 必须在 raise_for_status() 之前处理，否则会先抛 HTTPError 被转成 RequestsError，
            # 下面的 429 退避分支永远走不到；重试改为循环（原递归不会返回重试结果，且计数依赖实例状态）
            attempt = 1
            while zip_result.status_code == 429:
                logging.info('响应异常，响应码429，触发避退')
                if attempt <= 3:
                    attempt += 1
                    wait = 3 ** attempt + random.uniform(3, 5)
                    logging.info('请等待 %s 秒', wait)
                    time.sleep(wait)
                    # 原代码：zip_result = requests.get(url=download_url, stream=True, headers=headers, timeout=(10, 60))  # 这里的结果会覆盖上面zio_result的值，所有while循环才可以走得通
                    # 新增：重试前先关闭上一次未消费完的流式响应连接，避免连接占用泄漏
                    try:
                        zip_result.close()
                    except Exception:
                        pass
                    zip_result = requests.get(url=download_url, stream=True, headers=headers, timeout=(10, 60))  # 这里的结果会覆盖上面zio_result的值，所有while循环才可以走得通
                else:
                    raise DownloadError('次数耗尽，响应失败')

            zip_result.raise_for_status()
            logging.info('响应成功，开始下载')
            title = data.get('japanese_title') if data.get('japanese_title') else data.get('english_title')
            result_title = modify_title(title)

            path = os.path.join(self.path, f"{result_title}.zip")
            tmp_path = f'{path}.part'
            try:
                with open(tmp_path, 'wb') as file:
                    for chunk in zip_result.iter_content(chunk_size=8192):  # 流式下载
                        if chunk:  # 过滤空块
                            file.write(chunk)
                os.replace(tmp_path, path)
            except requests.exceptions.Timeout as exc:
                remove_partial(tmp_path)
                raise DownloadError(f"下载超时：{path}") from exc
            except requests.exceptions.RequestException as exc:
                remove_partial(tmp_path)
                raise DownloadError(f"下载请求失败：{path} ({exc})") from exc
            except OSError as exc:
                remove_partial(tmp_path)
                raise DownloadError(f"写入文件失败：{path} ({exc})") from exc
            except Exception as exc:
                remove_partial(tmp_path)
                raise DownloadError(f"未知异常：{path} ({exc})") from exc
            finally:
                # 新增：无论流式写入成功还是异常，均释放本次 HTTP 响应连接
                try:
                    zip_result.close()
                except Exception:
                    pass

            logging.info('漫画下载完成')
            return path  # 新增：成功时返回保存路径
        except RequestException as exc:
            raise RequestsError(f'漫画文件请求异常: ({exc})') from exc


def remove_partial(path):
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        logging.error('残留文件移除失败')


def modify_title(title):  # 修改文件名称问题
    # 新增：标题为空或非字符串时兜底，避免 re.sub 抛 TypeError
    if not title or not isinstance(title, str):
        title = 'untitled'
    # 新增：非法字符 + 所有控制字符（\r \n \t 等）统一替换为空格，并清理 Windows 不允许的结尾空格/点
    illegal_chars = r'[<>:"/\\|?*\x00-\x1f]'
    file_name = re.sub(illegal_chars, ' ', title)
    file_name = re.sub(r'\s+', ' ', file_name).strip().rstrip('. ')
    if not file_name:
        file_name = 'untitled'

    # 新增：Windows 保留设备名加前缀
    reserved = {'CON', 'PRN', 'AUX', 'NUL',
                *(f'COM{i}' for i in range(1, 10)),
                *(f'LPT{i}' for i in range(1, 10))}
    if file_name.upper() in reserved:
        file_name = f'_{file_name}'

    # 新增：限制文件名长度（Windows 路径总长有限制，给目录和 .part 后缀留余量）
    return file_name[:150]