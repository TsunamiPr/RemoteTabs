# Đưa RemoteTabs lên GitHub

## 0. Cảnh báo trước khi làm
- `sessions.json` chứa danh sách máy chủ và mật khẩu đã lưu. File này đã nằm trong `.gitignore`, **không được commit**. Nếu lỡ đẩy lên, hãy đổi hết mật khẩu liên quan (xoá file khỏi lịch sử chưa đủ).
- Không đưa private key (`id_rsa`, `*.pem`, `*.ppk`) hay file `.rdp` lên. `.gitignore` đã chặn sẵn.
- Nên tạo repo **Private** nếu chưa chắc.

## 1. Cài Git (một lần)
Tải https://git-scm.com/download/win, cài mặc định. Mở PowerShell:
```
git config --global user.name  "Tên của bạn"
git config --global user.email "email-dang-ky-github@example.com"
```

## 2. Tạo repo trống trên GitHub
Vào https://github.com/new, đặt tên (ví dụ `RemoteTabs`), chọn Private/Public. **Không** tick "Add README/.gitignore/license" (repo phải trống). Bấm Create repository.

## 3. Đẩy code lần đầu
Trong thư mục chứa `app.py`:
```
git init -b main
git add .
git status
```
Kiểm tra danh sách `git status`: **không** được thấy `sessions.json`. Rồi:
```
git commit -m "RemoteTabs v1.0.0"
git remote add origin https://github.com/TEN-BAN/RemoteTabs.git
git push -u origin main
```
Khi hỏi đăng nhập: GitHub không nhận mật khẩu tài khoản. Dùng **Personal Access Token** (GitHub > Settings > Developer settings > Personal access tokens > Fine-grained, quyền Contents: Read and write cho repo này) làm mật khẩu, hoặc cửa sổ đăng nhập trình duyệt của Git Credential Manager (cài kèm Git for Windows).

## 4. Gắn số phiên bản (tag) và Release
```
git tag -a v1.0.0 -m "Phiên bản 1.0.0"
git push origin v1.0.0
```
Chạy `build.bat`, nén thư mục `dist\RemoteTabs` thành `RemoteTabs-v1.0.0-win64.zip`. Trên GitHub: Releases > Draft a new release > chọn tag `v1.0.0` > dán nội dung từ `CHANGELOG.md` > kéo file zip vào mục Assets > Publish. (Không commit file zip vào repo.)

## 5. Mỗi lần cập nhật sau này
1. Sửa code.
2. Sửa `version.py` (vd. `1.0.1` sửa lỗi, `1.1.0` thêm tính năng, `2.0.0` thay đổi lớn) và thêm mục mới ở đầu `CHANGELOG.md`.
3. ```
   git add .
   git commit -m "Mô tả ngắn thay đổi"
   git push
   git tag -a v1.0.1 -m "1.0.1"
   git push origin v1.0.1
   ```
4. Build và tạo Release mới như bước 4.

## Lỡ commit sessions.json?
Nếu chưa push: `git rm --cached sessions.json` rồi `git commit --amend`. Nếu đã push: đổi mật khẩu các máy chủ trong file đó ngay, rồi xoá khỏi lịch sử (git filter-repo) hoặc xoá repo tạo lại.
