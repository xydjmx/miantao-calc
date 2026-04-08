# 面套成本计算器

在线版本（浏览器打开链接即可使用，无需安装）：

**https://share.streamlit.io/你的用户名/仓库名/main/miantao_app.py**

---

## 如何部署（操作一次，永久有效）

### 1. 创建 GitHub 账号
打开 https://github.com ，注册并登录（如已有账号跳过）

### 2. 创建新仓库
- 点击右上角 **+ → New repository**
- Repository name 填：`miantao-calc`
- 选择 **Private**（如果不想公开）
- 点击 **Create repository**

### 3. 上传代码文件
在新仓库页面：
- 点击 **uploading an existing file**
- 把这两个文件拖进去：
  - `miantao_app.py`
  - `requirements.txt`
- 点击 **Commit changes**

### 4. 连接 Streamlit Cloud
- 打开 https://streamlit.io/cloud
- 点击 **Connect GitHub account**
- 在 "App settings" 里选择：
  - Repository：`你的用户名/miantao-calc`
  - Branch：`main`
  - Main file path：`miantao_app.py`
- 点击 **Deploy!**

### 5. 获取访问链接
部署完成后，Streamlit 会给你一个类似这样的链接：
`https://用户名-miantao-calc.streamlit.app`

**把这个链接分享给任何人，对方用浏览器打开就能直接使用，无需安装任何东西。**

---

## 本地运行（如果有 Python 环境）
```bash
pip install -r requirements.txt
streamlit run miantao_app.py
```
