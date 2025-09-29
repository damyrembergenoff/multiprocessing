from multiprocessing import Process

def fibonacci(x):
    a1 = 1
    a2 = 2
    a3 = 3

    if x == 1:
        print(f"{1} - fibonacci soni 1")
    if x == 2:
        print("{2} - fibonacci soni 1")
    
    for i in range(3, x + 1, 1):
        a3 = a1 + a2
        a1 = a2
        a2 = a3
    
    print(f"{x} - fibonacci soni {a3}")

def trygetvalue(s: str):
    try:
        number = int(s)
        return True, number
    except:
        return False, 0

if __name__ == '__main__':
    processes = []
    while True:
        ok, number = trygetvalue(input("Enter the number: "))
        if ok:
            p = Process(target=fibonacci, args=(number,))
            p.start()
            processes.append(p)
        else:
            break
    
    for p in processes:
        p.join()