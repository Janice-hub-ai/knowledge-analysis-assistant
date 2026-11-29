import React from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App';
import AccountGate from './Account';
import './style.css';

createRoot(document.getElementById('root')!).render(
  <React.StrictMode><BrowserRouter><AccountGate><App /></AccountGate></BrowserRouter></React.StrictMode>,
);
