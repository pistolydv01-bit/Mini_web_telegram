importScripts('https://www.gstatic.com/firebasejs/10.14.1/firebase-app-compat.js');
importScripts('https://www.gstatic.com/firebasejs/10.14.1/firebase-messaging-compat.js');
firebase.initializeApp({apiKey:'AIzaSyBMZw8yXlUZoatQ8mVOzbqG0MJX9ixrztk',authDomain:'mahakal-2d136.firebaseapp.com',projectId:'mahakal-2d136',storageBucket:'mahakal-2d136.firebasestorage.app',messagingSenderId:'205423618473',appId:'1:205423618473:web:c053b5f610ffca327f7cb8'});
firebase.messaging().onBackgroundMessage(p=>self.registration.showNotification(p.data?.title||'Photo Studio',{body:p.data?.body||'',data:{url:'/'}}));
self.addEventListener('notificationclick',e=>{e.notification.close();e.waitUntil(clients.openWindow('/'));});
