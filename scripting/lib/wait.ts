/** `await Wait(3)` goes on three seconds later. */
export function Wait(seconds: number): Promise<void> {
    return new Promise(done => {
        setTimeout(() => done(), seconds * 1000);
    });
}
