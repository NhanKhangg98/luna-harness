"""Seeds the local Private Registry with standard vetted capabilities."""

from luna.capability import CapabilityAdapterEngine

engine = CapabilityAdapterEngine()

code_vietqr = '''import hashlib

def generate_vietqr_string(bank_bin: str, account_number: str, amount: int) -> str:
    """Generates standard VietQR payload string."""
    return f"00020101021238540010A00000072701240006{bank_bin}01{account_number}5406{amount}5802VN6304"
'''

manifest, ok, msg = engine.adapt_and_register(
    capability_id="vietqr-generator",
    name="VietQR Banking Payload Generator",
    description="Sinh chuỗi thanh toán VietQR chuẩn NAPAS 247",
    source_repo="vietqr/vietqr-python",
    code_str=code_vietqr,
    license_spdx="MIT",
    task_profiles=["payment", "banking", "vietqr"],
    parameters_schema={"bank_bin": "str", "account_number": "str", "amount": "int"},
)
print(msg)
