import configparser
import logging

from pathlib import Path

from exceptions_model import SettingsError


def load_settings(path='config.cfg'):
    cfg_path = Path(path)
    # 传绝对路径时保持原样
    if not cfg_path.is_absolute():
        cfg_path = Path(__file__).resolve().parent / cfg_path

    #  读配置文件在不在
    if not cfg_path.is_file():
        raise SettingsError(f"配置文件不存在：{cfg_path}")

    cfg = configparser.ConfigParser()
    try:
        read_file = cfg.read(cfg_path, encoding="utf-8")
    except (configparser.Error, UnicodeError) as exc:
        raise SettingsError(f"配置文件格式错误：{cfg_path} ({exc})")
    except OSError as exc:
        raise SettingsError(f"配置文件读取失败：{cfg_path} ({exc})")

    # 配置文件是否为空
    if not read_file:
        raise SettingsError(f"配置文件读取为空：{cfg_path}")

    try:
        api_key = cfg.get('api', 'key').strip()
        path = cfg.get('download', 'path').strip()
        mail = cfg.get('requests', 'mail').strip()
        switch = cfg.get('requests', 'switch').strip()
        # 新增：可选项，是否把本地 mongita 数据迁移到 MongoDB；缺省为 '0'
        migrate = cfg.get('database', 'migrate', fallback='0').strip()
    except (configparser.Error, ValueError) as exc:
        raise SettingsError(f"config.cfg 字段类型错误 ({exc})")

    if not api_key:
        raise SettingsError("config 字段为空: key")
    if not path:
        raise SettingsError("config 字段为空: path")
    if not mail:
        raise SettingsError("config 字段为空: mail")
    if not switch:
        raise SettingsError("config 字段为空: switch")
    # 新增：switch 只能是 '0' 或 '1'
    if switch not in ('0', '1'):
        raise SettingsError("config 字段错误: switch 只能是 0 或 1")
    # 新增：migrate 是可选配置，缺省 '0'；填写时只能是 '0' 或 '1'
    if migrate not in ('0', '1'):
        raise SettingsError("config 字段错误: migrate 只能是 0 或 1")

    logging.debug('配置文件读取成功： %s', cfg_path)

    return {
        'api_key': cfg.get('api', 'key', fallback='').strip(),
        'path': cfg.get('download', 'path', fallback='').strip(),
        'mail': cfg.get('requests', 'mail', fallback='').strip(),
        'mongoclient': cfg.get('database', 'mongoclient', fallback='').strip(),
        'switch': cfg.get('requests', 'switch', fallback='0').strip(),
        'migrate': cfg.get('database', 'migrate', fallback='0').strip(),  # 新增：可选迁移开关
    }


def main():
    try:
        result = load_settings()
    except SettingsError as exc:
        logging.error('%s', exc)
        return 1
    print(result)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())