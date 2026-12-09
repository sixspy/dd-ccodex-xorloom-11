# Xorloom（45）— 数控主轴黑匣

**所属领域**：系统与存储  
**子方向**：畸形字节流对抗编解码（定长梳状块 COMB + 异或校验带）

## 启动

```bash
docker compose up -d --build
```

浏览器访问 [http://127.0.0.1:14921](http://127.0.0.1:14921)  
默认账号：`loom01` / `loom01`

本地开发（免容器）：

```bash
pip install -r requirements.txt
set XORLOOM_DB=data/xorloom.sqlite
uvicorn xorloom.app:app --app-dir backend --reload --port 14911
```

## 页面

登录、梳状块投喂、切削迹预览、正式切削册、废块匣、温升内存板

## 测试

```bash
pytest -q
```

## 帧机理

固定宽度 COMB 头（32 字节）+ 定宽 TOTH 齿记录；末字节为异或校验带。  
非 TLV、非 SLIP/COBS、非分片位图。十五刀见 `CUTS.md`。