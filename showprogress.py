import time
import sys

numbers = []
print("for show progress")
def show_progress(i):
    sys.stdout.write(f"\rnumbers[{i}] = {numbers[i]}  ")
    sys.stdout.flush()

def main():
    for i in range(1, 11):
        numbers.append(i)
        time.sleep(0.3)
        show_progress(i-1)
    
    print("\n✅ Hammasi tugadi!")


if __name__ == "__main__":
    main()