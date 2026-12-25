# RemoteTabs

Trình remote đa tab, portable, cho Windows 11: **RDP** + **SSH** (có **X11 forwarding**) trong cùng một cửa sổ.

## Chạy
- **Chạy thử bằng Python:** `run.bat` (tự tạo venv, cài thư viện, chạy `app.py`).
- **Đóng gói portable (không cần cài gì trên máy dùng):** `build.bat` → lấy thư mục `dist\RemoteTabs\`,
  copy đi đâu cũng chạy `RemoteTabs.exe`. Python chỉ cần trên máy build.
- Dữ liệu (phiên, thư mục, ngôn ngữ, cài đặt) lưu ở `sessions.json` cạnh `RemoteTabs.exe`.

## Tham số dòng lệnh (ghi đè Cài đặt, không lưu lại)
```
RemoteTabs.exe --data D:\cfg\sessions.json
               --rdp-control {A0C63C30-F08D-4AB4-907C-34905D770C7D}   (CLSID hoặc ProgID)
               --rdp-dll C:\Windows\System32\mstscax.dll
               --xserver D:\tools\vcxsrv\vcxsrv.exe  --xserver-args ":{display} -multiwindow -auth {auth}"
               --x11-display 127.0.0.1:0                              (dùng X server đã chạy sẵn)
               --classic-frame                                        (tắt khung gốc Windows/Snap Layouts, dùng khung tự vẽ cũ)
```
Các giá trị này cũng đặt được trong hộp thoại **Cài đặt** (nút ⚙ góc dưới bên phải Trang chủ).

## Giao diện
- Một hàng tab duy nhất: các tab, nút **＋**, rồi **⛶ — ☐ ✕**. Chuột giữa trên tab = đóng tab. Cửa sổ bo góc kiểu Windows 11.
- **Chia màn hình kiểu Windows:** dùng khung cửa sổ gốc nên chạy được `Win+←/→/↑/↓`, kéo thanh tab sát mép màn hình
  (Aero Snap) và, trên Windows 11, **rê chuột vào nút ☐** để chọn bố cục chia 2/3/4. Ngoài ra có sẵn menu **Chia màn hình**
  (chuột phải vào chỗ trống trên hàng tab hoặc vào một tab): nửa trái/phải/trên/dưới, 1/4 bốn góc, 1/3 trái-giữa-phải, 2/3.
  `Ctrl+Alt+←/→` = nửa trái/phải, `Ctrl+Alt+↑` = phóng to, `Ctrl+Alt+↓` = khôi phục.
- **Toàn màn hình:** nút **⛶** hoặc `F11` - hàng tab vẫn nằm trên cùng. (`F11` bị ứng dụng bắt phím trước khi tới terminal;
  trong tab RDP hãy dùng nút ⛶.)
  Ở toàn màn hình, tab **RDP** gửi tổ hợp phím Windows (Alt+Tab, phím Win...) sang máy từ xa như mstsc (đổi trong Cài đặt →
  *Phím Windows trong RDP khi toàn màn hình*). Khi đó `F11` cũng đi sang máy từ xa - thoát toàn màn hình bằng nút **⛶**.
  Tab SSH không chặn phím hệ thống nên Alt+Tab vẫn chuyển cửa sổ bình thường.
- **Tách tab thành cửa sổ riêng:** kéo tab ra khỏi hàng tab (lên/xuống), hoặc chuột phải vào tab → *Tách tab ra cửa sổ riêng*;
  *Chuyển tab sang cửa sổ khác* để đưa tab về cửa sổ có sẵn. Phiên SSH giữ nguyên (không kết nối lại). Đóng tab cuối của
  cửa sổ phụ thì cửa sổ đó đóng; đóng cửa sổ cuối cùng thì thoát ứng dụng (và tắt X server nếu app đã bật).
- **Trang chủ:** hai khối RDP | SSH, mỗi khối là cây thư mục (màu ngẫu nhiên, hai thư mục kề nhau không trùng màu),
  kéo thả để sắp xếp, chuột phải để sửa/xoá. Hai nút cờ 🇻🇳/🇬🇧 đổi ngôn ngữ.

## RDP: lỗi "Không tạo được control RDP"
Ứng dụng tạo control `mstscax.dll` bằng **CLSID chính thức** (Client 12 → 5, rồi bản cũ), sau đó mới thử ProgID.
Nếu vẫn lỗi, tab hiện **báo cáo chẩn đoán** (kiến trúc Python, DLL có/không, CLSID đã đăng ký ở view 64/32-bit,
kết quả từng lần thử) — bấm *Sao chép* để gửi đi. Cách xử lý, theo thứ tự:
1. Cài đặt → **Đường dẫn mstscax.dll**: trỏ tới file DLL; ứng dụng tự đăng ký DLL đó cho **riêng user hiện tại**
   (ghi vào `HKCU\Software\Classes`, không cần Admin) rồi thử lại.
2. Hoặc đăng ký hệ thống bằng CMD Admin: `regsvr32 %SystemRoot%\System32\mstscax.dll`.
3. Cài đặt → **Control RDP**: ép một CLSID/ProgID cụ thể.
4. Python/EXE phải cùng kiến trúc (64/32-bit) với DLL đã đăng ký.

## SSH + X11 (chạy ứng dụng đồ hoạ Linux, ví dụ `cogconfig.sh` của IBM Cognos)
1. Việc chuyển tiếp X11 do nút **X11 ▶** ở Trang chủ quyết định: khi X server đang bật, **mọi phiên SSH mở sau đó** đều được
   bật forwarding (có `$DISPLAY`). Phiên đã mở trước khi bật X server thì không có `$DISPLAY` - đóng tab rồi mở lại phiên.
   Muốn loại riêng một phiên: đặt `"x11": "off"` trong `sessions.json` (các giá trị `true`/`false` cũ đều được coi là bật).
2. Đặt X server vào `x11\` cạnh `RemoteTabs.exe` (hoặc chỉ đường dẫn trong Cài đặt). Có sẵn script:
   `get_xserver.bat` tải **VcXsrv** về `x11\vcxsrv`. Cũng nhận `x11\Xming\Xming.exe`, hoặc VcXsrv/Xming đã cài
   trong Program Files.
3. **Bật X server thủ công:** nút **X11 ▶** ở góc dưới bên phải Trang chủ (cạnh nút ⚙); bấm lại (**X11 ■**) để tắt.
   Ứng dụng **không bao giờ tự bật** X server. Kết nối SSH sau đó sẽ tự bật forwarding; nếu X server chưa bật, tab chỉ in một
   dòng nhắc và mở shell bình thường. Trong shell chạy thẳng `./cogconfig.sh` - cửa sổ Linux hiện như cửa sổ Windows
   thường, có clipboard. Nhiều phiên SSH dùng chung một X server (và một cookie) nên chạy đồng thời được.
- Máy dùng chung nhiều user (nhiều X server cùng chạy): app tự chọn số display còn trống (`:11`, `:12`...); X server được chạy với
  `XAUTHORITY` trỏ tới file cookie riêng của phiên để các client nội bộ của VcXsrv xác thực được.
- Nếu X server tự thoát sau khi bật, nút X11 trở về ▶ và hiện hộp thoại ghi mã thoát, thời gian sống và vài dòng cuối của nhật ký
  `%TEMP%\remotetabs-xserver-<pid>.log` (dòng đầu là đúng dòng lệnh đã chạy). Có thể thử lại bằng chính dòng lệnh đó trong CMD.
- Khi ứng dụng GUI trên server không mở được màn hình, tab SSH in lý do ngay trong terminal: X server đã tắt, ứng dụng gửi
  cookie không khớp (thường do `~/.Xauthority` trên server còn bản ghi cũ), hoặc X server từ chối kèm nội dung lỗi.
- X server được chạy với **cookie xauth ngẫu nhiên** (`-auth`), không dùng `-ac`: máy lạ trong mạng không vào được
  cổng 6000+N. Windows Firewall có thể hỏi quyền lần đầu — chọn *Private*.
- Phía Linux cần: `X11Forwarding yes` trong `sshd_config`, cài `xauth`, và các thư viện X của ứng dụng.
  Server từ chối thì tab vẫn mở shell thường kèm thông báo.
- **Lưu ý bản quyền:** VcXsrv theo GPL; Xming bản miễn phí là bản cũ (6.9.0.31), bản mới yêu cầu donate.

## Prompt đẹp cho bash (không cài gì trên server)
Lúc kết nối, ứng dụng dò xem shell có phải **bash** không; nếu đúng thì đẩy một đoạn script thuần bash (qua `base64`, thường
có sẵn) để đặt `PS1`/`PROMPT_COMMAND` **chỉ cho phiên đó** - không ghi file nào trên server, hai dòng lệnh dò/nạp bị ẩn khỏi
màn hình và bị xoá khỏi `history`. Theme: **Powerline** (giống `agnoster`: user@host, thư mục rút gọn, nhánh git `+` khi có thay đổi,
mã lỗi `✗ n`) và **Clean** (2 dòng, `❯` đổi màu theo kết quả lệnh). Chọn theme chung ở Cài đặt → *Prompt đẹp cho bash*
(mặc định Powerline), hoặc riêng từng phiên (hộp thoại phiên → *Prompt shell*; trường `"prompt"` trong `sessions.json`:
`""` theo cài đặt chung, `off`, `powerline`, `clean`). zsh/fish/sh được bỏ qua êm, giữ prompt của server. Cần `base64` trên server;
nếu không, prompt giữ nguyên. Locale không phải UTF-8 vẫn hiển thị đúng.

## Mở file .rdp (CyberArk PSM, mstsc...)
File `.rdp` do CyberArk/mstsc tạo ra được mở thành một tab RDP của RemoteTabs, không lưu vào danh sách phiên (file CyberArk thường chỉ dùng một lần):
- Trang chủ → nút **📄 .rdp**; hoặc **kéo thả** file `.rdp` vào cửa sổ (thanh tab, Trang chủ, cây RDP/SSH); hoặc chuột phải file →
  **Mở bằng → RemoteTabs**. Nếu RemoteTabs đang chạy, file được mở thành tab mới trong cửa sổ đó (không bật thêm bản thứ hai).
- Cài đặt → **Đăng ký 'Mở bằng' cho .rdp** (chỉ ghi vào HKCU, không cần Admin, chỉ cho bản `RemoteTabs.exe` đã đóng gói) để RemoteTabs xuất hiện
  trong danh sách *Mở bằng*; có thể tick *Luôn dùng*. Tương đương dòng lệnh `RemoteTabs.exe --register-rdp` / `--unregister-rdp`.
- Đọc được file UTF-16/UTF-8. Áp dụng: `full address` (+ cổng), `username`/`domain`, `alternate shell` và `shell working directory` (CyberArk PSM),
  `gatewayhostname`/`gatewayusagemethod`, `authentication level`, `enablecredsspsupport`, `loadbalanceinfo`, chuyển hướng clipboard/ổ đĩa/máy in.
  Kích thước màn hình vẫn tự co theo cửa sổ. Mật khẩu `password 51:b:` của mstsc (DPAPI) không dùng lại được nên app hỏi mật khẩu khi mở
  (để trống nếu PSM không cần); không có ô "lưu mật khẩu" cho phiên từ file.
- Chưa kiểm thử với CyberArk/PSM thật: nếu kết nối không giống mstsc, so lại các dòng của file `.rdp` với danh sách ở trên.

## Tab SFTP (giống WinSCP)

* **Mở**: chuột phải một phiên SSH ở Trang chủ -> **Kết nối SFTP** (tab SFTP thay cho Trang chủ). Hoặc chuột phải một tab SSH đang chạy -> **Mở thư mục hiện tại trong tab mới (SFTP)** (cần bật theo dõi thư mục hiện tại: theme prompt powerline/clean/cwd); tab SFTP mở tại đúng thư mục đó, dùng lại mật khẩu của phiên.
* **Giao diện**: hai khối bo góc giống Trang chủ RDP | SSH (LOCAL màu xanh dương, SFTP/FTP màu xanh lá): trái là máy này (local), phải là máy SFTP. Mỗi khung có thanh địa chỉ (gõ đường dẫn rồi Enter), nút lên một cấp / home / làm mới, bấm tiêu đề cột để sắp xếp (thư mục luôn nằm trên), hộp "Hiện file ẩn".
* **Thao tác** (chuột phải hoặc phím tắt, cả hai khung): Mở (Enter / nhấp đúp), Mở bằng… (Windows: hộp thoại "Open with" của hệ thống), Sửa (F4), Thư mục mới (F7), File mới (Shift+F4), Đổi tên (F2), Xoá (Del, có hỏi; thư mục xoá cả nội dung), Quyền chmod (khung SFTP), Sao chép đường dẫn, Làm mới (Ctrl+R), Lên một cấp (Backspace / Alt+Up), F5 = sao chép sang khung bên kia.
* **Sao chép file**: kéo thả giữa hai khung (thả lên một thư mục để vào trong thư mục đó), hoặc F5 / nút "Tải lên ➜" / "➜ Tải xuống"; kéo file từ Windows Explorer thả vào cửa sổ cũng được. Sao chép cả thư mục, có thanh tiến độ và nút Huỷ, giữ nguyên ngày sửa. Khi file đích đã có sẽ hỏi: Ghi đè / Ghi đè tất cả / Ghi đè nếu nguồn mới hơn / Bỏ qua / Bỏ qua tất cả / Huỷ. File được ghi qua tên tạm `.rtpart` rồi đổi tên nên không để lại file dở khi huỷ hoặc lỗi.
* **Mở file trên máy SFTP**: tải về thư mục tạm, mở bằng chương trình mặc định (hoặc "Mở bằng…"); nếu bạn sửa và lưu, app hỏi có tải lên lại máy chủ không. Thư mục tạm được xoá khi đóng tab.
* Mất kết nối thì thanh trạng thái báo và nút **Kết nối lại** dùng lại thông tin cũ.
* Giới hạn: chưa kéo từ khung SFTP ra Explorer (hãy kéo sang khung trái); chưa có đồng bộ thư mục, di chuyển (move), hoặc đăng nhập bằng khoá có passphrase.

## Tìm file trong SFTP / FTP / local

* Bấm 🔍 trên tiêu đề khung (hoặc **Ctrl+F**, hoặc chuột phải -> Tìm file) để tìm trong thư mục đang mở của khung đó: khung phải tìm trên máy chủ (SFTP/FTP/FTPS), khung trái tìm trên máy này. Kết quả hiện dần, có nút **Dừng**.
* **Tìm tương đối**: `*` = nhiều ký tự bất kỳ, `?` = đúng một ký tự. Ví dụ `tmp*.txt` ra `tmp.txt`, `tmp1.txt`, `tmp33.txt`; `tmp?.txt` chỉ ra `tmp1.txt`. Mẫu không có `*` `?` được hiểu là "tên có chứa chuỗi này" (gõ `tmp` ra mọi tên chứa tmp, kể cả thư mục). Nhiều mẫu ngăn bằng `;` hoặc `,` (vd `*.log; tmp.txt`). Mặc định không phân biệt hoa/thường (có hộp tick để phân biệt).
* Tuỳ chọn: **Cả thư mục con** (mặc định bật), **File và thư mục / Chỉ file / Chỉ thư mục**.
* **Nhấp đúp** một kết quả (hoặc Enter) để nhảy tới thư mục chứa nó và chọn sẵn file. Chuột phải: Đi tới vị trí, Tải về máy này (khung phải) / Tải lên máy chủ (khung trái), Sao chép đường dẫn. Cột có thể sắp xếp.
* Giới hạn: tối đa 10000 kết quả và sâu 30 cấp, không đi theo liên kết thư mục (symlink); thư mục không đọc được bị bỏ qua. Tìm theo tên, không tìm theo nội dung file. Với thư mục rất lớn trên FTP/SFTP, tốc độ phụ thuộc vào số thư mục phải quét.

## FTP / FTPS (cổng 21) khai báo chung với phiên SSH

* Thêm phiên trong khối **SSH**, ô **"Kiểu kết nối"** chọn **FTP** hoặc **FTPS (FTP qua TLS)**; cổng tự đổi 22 -> 21 (cổng bạn tự nhập được giữ nguyên). Trong cây phiên có nhãn `[FTP]` / `[FTPS]`.
* Bấm vào phiên đó là **mở thẳng tab FTP** (không có terminal), cùng giao diện hai khung và mọi chức năng như tab SFTP: thêm/sửa/xoá/đổi tên, Mở / Mở bằng… / Sửa rồi tự hỏi tải lên lại, kéo thả giữa hai khung và từ Explorer, hỏi trước khi ghi đè, tiến độ + huỷ, kết nối lại. Hai tab FTP dùng hai kết nối riêng (thao tác và truyền file) nên duyệt thư mục khi đang tải vẫn mượt.
* **Để trống tên người dùng = đăng nhập ẩn danh (anonymous)**, không hỏi mật khẩu.
* Liệt kê file bằng MLSD (nếu máy chủ hỗ trợ và có trả kết quả), nếu không thì vào thư mục rồi dùng LIST: đọc được định dạng Unix (nhiều biến thể: ls -l, ACL, thiếu cột group, tên có dấu cách) và định dạng Windows/IIS (`10-29-26 09:15AM <DIR> tên`). Nếu máy chủ trả về định dạng lạ, app hiện hộp thoại kèm dòng mẫu thay vì để khung trống. Ngày sửa được đặt lại sau khi tải lên nếu máy chủ hỗ trợ MFMT. Chmod dùng `SITE CHMOD` (tuỳ máy chủ). Chế độ passive.
* Phiên FTP không có mục "Kết nối SFTP" trong menu chuột phải (vì đây không phải SSH). Trường `kind` trong sessions.json: `""` (SSH), `"ftp"`, `"ftps"`.
* Giới hạn: FTPS chỉ dạng explicit (AUTH TLS, thường cổng 21), không kiểm tra chứng chỉ máy chủ (chấp nhận chứng chỉ tự ký); chưa hỗ trợ FTPS implicit (cổng 990).

## Mở thư mục hiện tại trong WinSCP
Chuột phải vào một **tab SSH** → *Mở thư mục hiện tại trong WinSCP*: chạy `WinSCP.exe sftp://user:mật-khẩu@host:port/thư/mục/` với
đúng host/port/user/mật khẩu của phiên, WinSCP mở thẳng thư mục bạn đang đứng trong terminal.
- Đường dẫn WinSCP.exe đặt trong **Cài đặt → WinSCP** (hoặc `--winscp`); để trống thì app tự tìm `winscp\WinSCP.exe` cạnh chương trình
  (bản portable của WinSCP), rồi tới Program Files / LocalAppData.
- Thư mục hiện tại lấy từ chuỗi OSC 7 mà prompt bash phát ra mỗi lần hiện dấu nhắc (theme *Powerline*, *Clean*, hoặc
  *Giữ prompt cũ, chỉ theo dõi thư mục hiện tại*). Nếu tắt prompt (*Tắt*) hoặc shell không phải bash, WinSCP mở ở thư mục home -
  riêng zsh có thể tự bật bằng: `precmd() { print -Pn "\e]7;file://${HOST}${PWD// /%20}\a" }` trong `~/.zshrc`.
- Mật khẩu nằm trong tham số dòng lệnh của WinSCP (người dùng khác trên máy dùng chung thường không xem được, nhưng admin thì có).
  Phiên dùng khoá SSH/agent (không lưu mật khẩu) thì WinSCP tự hỏi hoặc dùng khoá.

**Biết thư mục hiện tại khi prompt = Tắt**: nếu prompt không đẩy được OSC 7 (chọn "Tắt (giữ prompt của server)", hoặc shell không phải bash như zsh/dash), app hỏi shell đúng lúc bạn bấm "Mở trong WinSCP" / "Mở thư mục hiện tại trong tab mới (SFTP)": gửi một dòng ẩn ` printf ... "$PWD"` (có dấu cách đầu dòng), chặn phần hiển thị của nó và xoá dòng prompt cũ nên màn hình không có gì thừa. Chỉ làm khi con trỏ đang đứng sau một prompt trống (dòng kết thúc bằng `$ # % >`); nếu terminal đang chạy chương trình (vim, sleep...) hoặc bạn đang gõ dở thì app không gõ gì vào mà mở ở thư mục gốc của user và báo lý do. Dòng lệnh có thể xuất hiện một lần trong history của server nếu shell không bật bỏ qua lệnh có dấu cách (HISTCONTROL=ignorespace / HIST_IGNORE_SPACE). Muốn luôn đúng và không đụng history: chọn "Giữ prompt cũ, chỉ theo dõi thư mục hiện tại".

### Thanh đường dẫn SFTP / FTP
- Đường dẫn hiển thị dạng các ô bấm được: `/u01/tmp/abc` → `u01 › tmp › abc`; bấm `u01` để nhảy thẳng về `/u01`. Đường dẫn quá dài sẽ ẩn bớt cấp bên trái vào nút `…` (bấm để chọn).
- Bấm vào vùng trống bên phải (hoặc Ctrl+L) để gõ đường dẫn. Phím **Tab** gợi ý như shell: Tab lần 1 điền phần chung, Tab tiếp theo hiện danh sách thư mục; hỗ trợ `~`, đường dẫn tương đối; chỉ gợi ý thư mục, thư mục ẩn khi gõ ".".
- Kết quả tìm kiếm: chuột phải có **Mở**, **Mở bằng…**, **Sửa**, Đi tới vị trí.

## Máy chủ SSH đời cũ
Lỗi *Incompatible ssh peer (no acceptable host key)* xảy ra khi máy chủ chỉ có host key `ssh-rsa` (SHA-1) mà paramiko bản mới đã bỏ. RemoteTabs tự bật lại kiểu này và kết nối lại (cho cả SSH và SFTP). Nếu máy chủ chỉ có `ssh-dss` thì không hỗ trợ được: cần thêm host key hiện đại trên máy chủ (`ssh-keygen -A`, restart sshd).

## Thanh tab
Tab bo 4 góc (10px), tab đang chọn cùng chiều cao, chữ thường. Màu thanh tab mặc định trùng màu nền giao diện; đổi tại Cài đặt → Giao diện → **Màu thanh tab** (bảng màu có sẵn hoặc *Chọn màu khác…*). Màu chữ/nút tự đổi sáng/tối theo độ sáng của màu bạn chọn.

## Tên file không phải UTF-8
Máy chủ dùng bảng mã cũ (tên file có byte không phải UTF-8) từng gây lỗi `'utf-8' codec can't decode byte ...`. Giờ SFTP giữ nguyên byte gốc (hiển thị theo cp1252, thao tác vẫn đúng tên thật); FTP cũng giữ nguyên byte gốc (bảng mã khoan dung, không còn lỗi giữa chừng làm lệch phản hồi kiểu `200 Type set to A`). Với tên như vậy, tải về máy Windows có thể không tạo được file nếu tên chứa ký tự không hợp lệ.

## Màu tab theo loại kết nối / cột SFTP
- Cài đặt → Giao diện → **Tab RDP / Tab SSH / Tab SFTP / FTP**: chọn màu riêng cho từng loại (nút *Mặc định* để bỏ). Tab đang chọn dùng đúng màu đó, tab còn lại là bản nhạt hơn; chữ tự đổi sáng/tối.
- Cửa sổ SFTP/FTP: kéo đổi độ rộng *tất cả* cột (Tên, Kích thước, Ngày sửa, Quyền). Cho tới khi bạn tự kéo, cột Tên tự giãn lấp chỗ trống; sau đó giữ nguyên độ rộng bạn chọn. Hộp tìm kiếm cũng vậy.

## Mở / Sửa file trên SFTP, FTP
Cả *Mở*, *Mở bằng…* và *Sửa* đều tải file về thư mục tạm và **theo dõi**: khi bạn lưu file trong trình soạn thảo (Notepad, Notepad++…), app hỏi có tải lên lại máy chủ không. Mặc định *Mở* (nhấp đúp/Enter) cũng mở bằng trình soạn thảo, **không chạy** file `.sh/.bat/.exe`; đổi lại sang chương trình mặc định của Windows tại Cài đặt → “Mở file (nhấp đúp) bằng”. *Sửa* (F4) mở bằng trình soạn thảo trong Cài đặt → “Trình soạn thảo cho Sửa”; để trống thì tự tìm Notepad++, không có thì dùng Notepad.

Khi ghi đè một file đã có trên máy chủ (Sửa/Mở rồi lưu, hoặc kéo thả đè), app **ghi tại chỗ** vào chính file đó: giữ nguyên chủ sở hữu, nhóm, quyền (vd 744), ACL, hard link — không đổi gì ngoài nội dung (và ngày sửa). Chỉ sửa được file mà tài khoản đăng nhập có quyền ghi; không có quyền thì báo lỗi. Đánh đổi: nếu mạng đứt giữa chừng khi đang ghi, file trên máy chủ có thể bị ghi dở (khác với cách cũ ghi file tạm rồi đổi tên). File mới (chưa có) vẫn tải lên qua file tạm.

## Máy chủ MFT / SFTP chậm hoặc chặn nhiều kênh
Kết nối SSH/SFTP giờ: (1) khi có mật khẩu thì không thử agent/khoá riêng (mỗi khoá là một lần xác thực, MFT hay chậm hoặc ngắt); (2) tự thử lại bằng *keyboard-interactive* nếu máy chủ không cho `password` (như WinSCP); (3) tab SFTP cần 2 kênh — máy chủ chỉ cho 1 kênh thì dùng chung, không treo; (4) thời gian chờ chỉnh được tại Cài đặt → “Thời gian chờ kết nối SSH/SFTP” (mặc định 30 s; chờ banner/xác thực +15 s). Lỗi timeout hiện rõ nguyên nhân và gợi ý.

## Đăng nhập bằng private key
Trong form phiên SSH có ô **Private key** (nút … để chọn file): OpenSSH (`-----BEGIN OPENSSH PRIVATE KEY-----`) hoặc PEM, loại RSA / ECDSA / Ed25519, ở bất kỳ thư mục nào. Public key tương ứng phải nằm trong `~/.ssh/authorized_keys` trên server. Dùng cho cả terminal SSH, tab SFTP và WinSCP (`/privatekey=`). Key không có passphrase: kết nối luôn, không hỏi gì. Key có passphrase: app hỏi passphrase (có thể lưu như mật khẩu). Để trống ô Private key thì dùng mật khẩu như cũ. Key `.ppk` của PuTTY cần đổi sang OpenSSH (PuTTYgen → Conversions → Export OpenSSH key). Không áp dụng cho FTP/FTPS.

## Icon ứng dụng
Đặt file `app_icon.ico` cùng thư mục với `build.bat`: khi build, nó được dùng làm icon của RemoteTabs.exe và icon cửa sổ/taskbar. Không có file thì dùng icon mặc định. Khi chạy từ mã nguồn (run.bat), file cạnh app.py cũng được nhận.

## Giao diện sáng / tối
Cài đặt (bánh răng ở Trang chủ) → **Giao diện → Chế độ màu**: *Tối*, *Sáng* hoặc *Theo Windows*. Áp dụng ngay khi bấm OK, không cần mở lại. Thanh tiêu đề của hộp thoại (Tìm file, Cài đặt...) cũng đổi theo (Windows 10 1809+/11). Màn hình terminal đổi bảng màu tương ứng (nền sáng dùng bảng ANSI đậm hơn để dễ đọc).

## Oh My Zsh / zsh / powerlevel10k
Oh My Zsh là bộ theme/plugin chạy **bên trong zsh trên máy Linux**, nên không cần "nhúng": cài như bình thường
trên server (`sh -c "$(curl -fsSL https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/tools/install.sh)"`)
rồi SSH vào, terminal của RemoteTabs hiển thị trực tiếp. Đã kiểm thử với Oh My Zsh thật (theme `agnoster`, plugin
`git`, `zsh-autosuggestions`, `zsh-syntax-highlighting`): màu 256, gợi ý xám + phím → để chấp nhận, highlight lệnh,
lịch sử ↑, đổi kích thước cửa sổ, nhánh git, dán nhiều dòng an toàn (bracketed paste).
- Ký tự phân cách powerline (``) được **tự vẽ**, nên agnoster đẹp ngay cả khi không có font đặc biệt.
- Theme dùng nhiều icon (powerlevel10k, v.v.) cần **Nerd Font**: tải *CaskaydiaCove Nerd Font Mono* hoặc
  *MesloLGS NF* (`nerdfonts.com`), chép file `.ttf` vào thư mục `fonts\` cạnh `RemoteTabs.exe` — ứng dụng tự nạp và tự ưu
  tiên (không cần cài font vào Windows). Chọn font/cỡ chữ cụ thể trong Cài đặt → *Terminal SSH*.
- Nếu muốn dùng chính giao diện này cho zsh **cục bộ** (WSL), hiện chạy qua SSH tới WSL; shell cục bộ trực tiếp chưa có.

## Phím tắt trong tab SSH
- `F11` toàn màn hình · `Ctrl+Alt+←/→/↑/↓` chia/phóng to/khôi phục cửa sổ
- `Ctrl+A..Z` gửi mã điều khiển thật (Ctrl+C, Ctrl+R, Ctrl+D…) · dán nhiều dòng dùng bracketed paste khi shell bật
- Chọn bằng chuột = tự copy · chuột phải (không có vùng chọn) / `Shift+Insert` / `Ctrl+Shift+V` = dán
- `Ctrl+Shift+C` = copy · lăn chuột / `Shift+PgUp/PgDn` = cuộn lịch sử (5000 dòng) · Enter để nối lại khi mất kết nối.

## Phiên bản

Số phiên bản (dạng `MAJOR.MINOR.PATCH`) nằm duy nhất trong `version.py`. Hiện ở tiêu đề cửa sổ, góc dưới hộp Cài đặt, thuộc tính file `RemoteTabs.exe` (chuột phải > Details) và `RemoteTabs.exe --version`. Khi phát hành: sửa `version.py`, thêm mục vào `CHANGELOG.md`, build, commit, gắn tag `vX.Y.Z` (xem `GITHUB.md`).

## Giới hạn đã biết
- Terminal dùng `pyte`, **không hỗ trợ màn hình phụ (alternate screen)**: `vim`, `htop`, `less`, `nano` dùng được
  nhưng khi thoát có thể để lại nội dung trên màn hình.
- SSH tự chấp nhận host key lần đầu (AutoAddPolicy), không lưu `known_hosts`.
- RDP đặt `AuthenticationLevel = 0` (không chặn khi chứng chỉ tự ký). Dùng trong mạng tin cậy.
- Chưa có shell cục bộ (cmd/PowerShell/WSL), tunnel, SFTP.
- Tách/chuyển tab: tab RDP dùng ActiveX nên việc đổi cửa sổ chứa chưa kiểm thử được trên Windows thật; nếu tab RDP bị trắng sau khi tách, hãy mở lại phiên trong cửa sổ mới.
- Khung cửa sổ gốc (Snap Layouts) chưa kiểm thử trên Windows thật; nếu cửa sổ lỗi hiển thị, chạy với `--classic-frame`.
