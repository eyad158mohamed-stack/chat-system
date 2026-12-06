import socket
import qrcode
import uvicorn

def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()

if __name__ == "__main__":
    url = f"http://{lan_ip()}:8000"
    print("\nOpen this on the phones:", url, "\n")
    qr = qrcode.QRCode()
    qr.add_data(url)
    qr.make(fit=True)
    qr.print_ascii()
    uvicorn.run("server.app:app", host="0.0.0.0", port=8000)