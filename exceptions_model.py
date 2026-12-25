class NhentaiError(Exception):
    """nhentai中所有异常的基类"""
    def __init__(self, message: str = "", **content):
        super().__init__(message)
        self.message = message
        self.content = content

    def __str__(self):
        if not self.content:
            return self.message
        return f"{self.message} | {self.content}"


class SettingsError(NhentaiError):
    """配置文件缺失、格式错误，或必填项为空/类型不对"""
    pass


class FavoriteError(NhentaiError):
    """收藏文件操作异常"""
    pass


class DownloadError(NhentaiError):
    """下载过程出现的异常"""
    pass


class RequestsError(NhentaiError):
    """请求过程中出现的异常"""
    pass


class DataBaseError(NhentaiError):
    """数据库请求相关问题"""
    pass


class MongoDBError(DataBaseError):
    """mongodb相关问题"""
    pass