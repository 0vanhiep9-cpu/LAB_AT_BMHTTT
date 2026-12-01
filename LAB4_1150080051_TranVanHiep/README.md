# LAB 4 - Trao đổi khóa Diffie–Hellman và TCP Socket

**Họ và tên:** Trần Văn Hiệp
**MSSV:** 1150080051
**Lớp:** 11_ĐH_THMT

**Video demo:** https://youtu.be/ig9_zEGu1EA
**Git:** http://github.com/0vanhiep9-cpu/LAB_AT_BMHTTT/tree/main/LAB4_1150080051_TranVanHiep

## Hướng dẫn chạy chương trình

1.  **Yêu cầu phần mềm:**
    *   JDK 17 hoặc 21 (có thể dùng OpenJDK).
    *   Apache NetBeans (bản 20 trở lên).
    *   SQL Server Express (cổng 14333) + SQL Server Management Studio (SSMS).
    *   Kết nối Internet (để Maven tải thư viện lần đầu).

2.  **Chuẩn bị cơ sở dữ liệu:**
    *   Mở SSMS, kết nối vào `localhost\SQLEXPRESS`.
    *   Chạy script `01_Tao_CSDL.sql` để tạo database `LAB4_DHSocket` và bảng `EventHistory`.
    *   Chạy script `02_Tao_User_SQL.sql` để tạo user `lab4_user` với mật khẩu `LabUser@2026`.
    *   Chạy script `03_Kiem_Tra.sql` để xem lịch sử thao tác đã lưu.

3.  **Chạy dự án Java (NetBeans):**
    *   Mở project `LAB4_DHSocket` trong NetBeans.
    *   Nhấp chuột phải vào project, chọn **Clean and Build** (Shift+F11) để Maven tải thư viện cần thiết (`mssql-jdbc`).
    *   Nhấp chuột phải vào project, chọn **Run** (F6) hoặc nhấn F6 để chạy menu chính `frm_Menu`.
    *   Trên menu chính, chọn **Kết nối SQL Server** → nhập mật khẩu → **Test Connection** để bật lưu lịch sử.

4.  **Bài 4.1 - Diffie–Hellman (Alice – Bob – DESCS):**
    *   Mở **4.1 Alice** và **4.1 Bob**.
    *   Alice bấm **Alice's Key Generate** trước, sau đó Bob bấm **Bob's Key Generate**.
    *   Alice bấm **Bob's Key Display**, Bob bấm **Alice's Key Display**.
    *   Cả hai bấm **Make Secret Key** (vân tay SHA-256 phải giống nhau) rồi **Encrypt Secret Key** (tạo `A.txt`, `B.txt` trong thư mục `data_lab4`).
    *   Mở **4.1 DESCS**: **Open Alice's Key** → nhập bản rõ → **Encrypt**; sau đó **Open Bob's Key** → **Decrypt** để kiểm tra bản rõ hiện lại đúng.

5.  **Bài 4.2 - Diffie–Hellman với TCP Socket:**
    *   Chế độ dòng lệnh: chạy `socket_Server.java` (Run File) trước, rồi chạy `socket_Client.java`, gõ thông điệp vào tab Output của client (gõ `exit` để thoát).
    *   Chế độ giao diện: mở **4.2 Socket Server** → **Start** (cổng 12345); mở **4.2 Socket Client** → **Connect** → nhập thông điệp → **Send to Server**.
    *   Server hiển thị bản mã AES-GCM nhận được và bản rõ sau khi giải mã.

6.  **Xem lịch sử:**
    *   Trên menu chính chọn **Xem lịch sử** để xem các sự kiện (GENERATE_KEY, MAKE_SECRET, ENCRYPT, START, CONNECT, SEND, RECEIVE...).
