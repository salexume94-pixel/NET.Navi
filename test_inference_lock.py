from inference_runtime import inference_lock

with inference_lock():
    input("Lock acquired. Press Enter to release.")
